"""Read a person's public pages and turn them into facts an email may cite.

Only two sources, both free and public: the company website (homepage, about/team pages, RSS or
Atom feed). Every fact keeps its URL, because the writer must name where it came from and the claim
check compares the email against these strings.

No LinkedIn: the scrapers broke its terms and the APIs that replaced them are gone. For ten emails a
person you picked yourself beats anything a scraper would return.
"""
from __future__ import annotations

import re
import socket
import ipaddress
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from html import unescape
from urllib.parse import urljoin, urlparse

UA = "Mozilla/5.0 (compatible; personal-outreach/1.0; +https://github.com/Dakshcore)"
MAX_BYTES = 500_000
MAX_AGE_DAYS = 180

_TAGS = re.compile(r"<(script|style|noscript)\b.*?</\1>", re.I | re.S)
_BLOCK = re.compile(r"</(p|div|li|h[1-6]|tr|section|article)>|<br\s*/?>", re.I)
_LINK = re.compile(r"""<link\b[^>]*>""", re.I)
_META = re.compile(r"""<meta\b[^>]*>""", re.I)

# Tools a page loads. A match is a fact about the page, not a guess about the company.
TECH = {
    "Shopify": "cdn.shopify.com", "HubSpot": "js.hs-scripts.com", "WordPress": "/wp-content/",
    "Webflow": "assets.website-files.com", "Intercom": "widget.intercom.io", "Stripe": "js.stripe.com",
    "Segment": "cdn.segment.com", "Zendesk": "static.zdassets.com", "HubSpot forms": "forms.hsforms.com",
    "Calendly": "assets.calendly.com", "Next.js": "/_next/static/", "Squarespace": "static1.squarespace.com",
}


def text_of(markup: str) -> str:
    """Visible text: scripts and styles dropped, block tags become line breaks, whitespace collapsed."""
    body = _BLOCK.sub("\n", _TAGS.sub(" ", markup or ""))
    body = re.sub(r"<[^>]+>", " ", body)
    lines = [re.sub(r"[ \t\xa0]+", " ", unescape(line)).strip() for line in body.split("\n")]
    return "\n".join(line for line in lines if line)


def attr(tag: str, name: str) -> str | None:
    found = re.search(rf"""\b{name}\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", tag, re.I)
    return next((g for g in found.groups() if g is not None), None) if found else None


def meta_of(markup: str, base: str = "https://example.com/") -> dict:
    """Title, description and the feed links the page advertises."""
    title = re.search(r"<title[^>]*>(.*?)</title>", markup or "", re.I | re.S)
    out = {"title": text_of(title.group(1)) if title else None, "description": None, "feeds": []}
    for tag in _META.findall(markup or ""):
        key = (attr(tag, "name") or attr(tag, "property") or "").lower()
        if key in ("description", "og:description") and not out["description"]:
            out["description"] = (attr(tag, "content") or "").strip()[:400] or None
    for tag in _LINK.findall(markup or ""):
        rel = (attr(tag, "rel") or "").lower()
        kind = (attr(tag, "type") or "").lower()
        href = attr(tag, "href")
        if "alternate" in rel and kind in ("application/rss+xml", "application/atom+xml") and href:
            out["feeds"].append(urljoin(base, unescape(href)))
    return out


def tech_of(markup: str) -> list[str]:
    return [name for name, mark in TECH.items() if mark in (markup or "")]


def feed_items(markup: str, limit: int = 5, max_age_days: int = MAX_AGE_DAYS) -> list[dict]:
    """Recent posts from an RSS or Atom document, newest first, older than the cutoff dropped."""
    try:
        root = ET.fromstring(markup)
    except ET.ParseError:
        return []
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    entries = root.findall(".//item") or root.findall(".//atom:entry", ns)
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    out = []
    for entry in entries:
        title = (entry.findtext("title") or entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
        link = (entry.findtext("link") or entry.findtext("atom:link", default="", namespaces=ns) or "").strip()
        if not link:
            node = entry.find("atom:link", ns)
            link = (node.get("href") if node is not None else "") or ""
        raw = (entry.findtext("pubDate") or entry.findtext("atom:updated", default="", namespaces=ns) or "").strip()
        when = None
        for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z"):
            try:
                when = datetime.strptime(raw, fmt)
                break
            except ValueError:
                continue
        if when is None:
            try:
                when = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError:
                when = None
        if when and when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if when and when < cutoff:
            continue
        if title:
            out.append({"title": title[:200], "url": link[:500], "when": when})
    out.sort(key=lambda x: x["when"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return out[:limit]


def _is_global(address) -> bool:
    """True for a public IP. Link-local, loopback and private all fail."""
    try:
        return ipaddress.ip_address(str(address).split("%")[0]).is_global
    except ValueError:
        return False


def allowed(url: str, allow_private: bool = False) -> bool:
    """Only public web addresses, so a lead list cannot point the tool at the local network."""
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    if allow_private:
        return True
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    return bool(infos) and all(_is_global(i[4][0]) for i in infos)


def fetch(url: str, client=None, allow_private: bool = False) -> tuple[str, str] | None:
    """GET a page or feed. Returns (final url, text) or None. Redirects are followed by httpx and re-checked."""
    import httpx

    if not allowed(url, allow_private):
        return None
    own = client is None
    client = client or httpx.Client(headers={"user-agent": UA}, timeout=15, follow_redirects=True)
    try:
        with client.stream("GET", url) as response:
            final = str(response.url)
            if response.status_code != 200 or not allowed(final, allow_private):
                return None
            body = b""
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    break
            return final, body[:MAX_BYTES].decode(response.encoding or "utf-8", errors="replace")
    except Exception:
        return None
    finally:
        if own:
            client.close()


def site_url(person: dict) -> str | None:
    site = (person.get("website") or "").strip()
    if site:
        return site if re.match(r"https?://", site, re.I) else f"https://{site}"
    domain = (person.get("domain") or person.get("email", "").rsplit("@", 1)[-1]).strip().lower()
    if not domain or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", domain):
        return None
    return f"https://{domain}"


def facts_for(person: dict, client=None) -> list[dict]:
    """Up to eight citable facts about this person and their company, each with its source URL."""
    out: list[dict] = []
    base = site_url(person)
    if not base:
        return out
    page = fetch(base, client)
    if not page:
        return out
    final, markup = page
    info = meta_of(markup, final)
    if info["description"]:
        out.append({"kind": "company", "text": f"Their site says: {info['description']}", "url": final})
    feeds = [urljoin(final, f) for f in info["feeds"]] or [urljoin(final, "/feed"), urljoin(final, "/rss.xml")]
    for feed in feeds[:2]:
        got = fetch(feed, client)
        if not got:
            continue
        items = feed_items(got[1])
        if items:
            titles = "; ".join(f"\"{i['title']}\"" for i in items[:3])
            out.append({"kind": "post", "text": f"Recent posts from their site: {titles}", "url": got[0]})
            break
    tech = tech_of(markup)
    if tech:
        out.append({"kind": "tech", "text": f"Their site loads: {', '.join(tech[:4])}", "url": final})
    profile = (person.get("profile_url") or "").strip()
    if profile:
        got = fetch(profile, client)
        if got:
            body = text_of(got[1])
            name = person.get("name") or ""
            index = body.lower().find(name.lower()) if name else -1
            block = body[max(0, index - 200): index + 600] if index >= 0 else body[:600]
            block = re.sub(r"\n+", " ", block).strip()
            if block:
                out.append({"kind": "profile", "text": f"Their page reads: {block[:400]}", "url": got[0]})
    note = (person.get("note") or "").strip()
    if note:
        out.append({"kind": "manual", "text": note, "url": person.get("note_url") or "typed by you"})
    return out[:8]
