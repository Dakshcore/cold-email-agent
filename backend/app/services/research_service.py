"""Research: before anything is written to a lead, collect a few true facts about them, each with its source.
The email writer may only open with one of these facts, and the send log records which one.

Sources, all free and read without logging in anywhere:
- the company website (the lead's `website`, or the domain of their work address): what the company says
  it does, and which well-known tools the page loads;
- the site's RSS or Atom feed: recent posts and news, with their dates;
- facts the user typed in or imported, with the source they gave.
Funding rounds, job postings and paid news feeds are not read: they need paid data providers."""
import asyncio, ipaddress, logging, re, socket, uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import urljoin, urlparse
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.models.lead import Lead
from app.models.research import Evidence
from app.services.dns_automation import FREE_MAIL
from app.services.audit import AuditService

logger = logging.getLogger("cold_email_agent")

MAX_BYTES = 500_000
# Tools a page shows by loading them. A match is a fact about the page, not a guess.
TECH = {"Shopify": "cdn.shopify.com", "HubSpot": "js.hs-scripts.com", "WordPress": "/wp-content/", "Webflow": "assets.website-files.com",
        "Intercom": "widget.intercom.io", "Segment": "cdn.segment.com", "Stripe": "js.stripe.com", "Zendesk": "static.zdassets.com",
        "Hotjar": "static.hotjar.com", "Squarespace": "static1.squarespace.com", "Wix": "static.wixstatic.com", "Next.js": "/_next/static/"}
# Order in which facts are offered to the writer: something they did recently beats what they are.
PREFERENCE = {"post": 0, "manual": 1, "profile": 2, "company": 3, "tech": 4}

class ResearchService:
    @staticmethod
    def site_for(lead: Lead) -> str | None:
        """The website to read: the one imported with the lead, else the domain of a work address."""
        if lead.website and lead.website.strip():
            site = lead.website.strip()
            return site if re.match(r"https?://", site, re.I) else f"https://{site}"
        domain = lead.email.rsplit("@", 1)[-1].strip().lower() if "@" in (lead.email or "") else ""
        if not domain or domain in FREE_MAIL: return None
        return f"https://{domain}"

    @staticmethod
    async def _allowed(url: str) -> bool:
        """Only public web addresses. A lead list must not be able to point the server at its own network."""
        parts = urlparse(url)
        if parts.scheme not in ("http", "https") or not parts.hostname: return False
        if settings.research_allow_private_hosts: return True
        try: infos = await asyncio.to_thread(socket.getaddrinfo, parts.hostname, parts.port or (443 if parts.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
        except OSError: return False
        return bool(infos) and all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)

    @staticmethod
    async def fetch(client: httpx.AsyncClient, url: str) -> tuple[str, str] | None:
        """GET a page, following up to three redirects, each one checked. Returns (final url, text) or None."""
        for _ in range(4):
            if not await ResearchService._allowed(url): return None
            try:
                async with client.stream("GET", url, follow_redirects=False, timeout=15) as r:
                    if r.is_redirect and r.headers.get("location"): url = urljoin(url, r.headers["location"]); continue
                    if r.status_code != 200: return None
                    body = b""
                    async for chunk in r.aiter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES: break
                    return url, body[:MAX_BYTES].decode(r.encoding or "utf-8", errors="replace")
            except httpx.HTTPError: return None
        return None

    @staticmethod
    def _clean(text: str) -> str:
        return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()

    @staticmethod
    def _attr(tag: str, name: str) -> str | None:
        found = re.search(rf"""\b{name}\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", tag, re.I)
        return next((g for g in found.groups() if g is not None), None) if found else None

    @staticmethod
    def parse_homepage(page: str, url: str) -> dict:
        """What the homepage says about the company, the feeds it links to and the tools it loads."""
        out = {"description": None, "feeds": [], "tech": []}
        for tag in re.findall(r"<meta\b[^>]*>", page, re.I):
            key = (ResearchService._attr(tag, "name") or ResearchService._attr(tag, "property") or "").lower()
            if key in ("description", "og:description") and not out["description"]:
                out["description"] = ResearchService._clean(ResearchService._attr(tag, "content") or "")[:400] or None
        for tag in re.findall(r"<link\b[^>]*>", page, re.I):
            kind = (ResearchService._attr(tag, "type") or "").lower()
            if "alternate" in (ResearchService._attr(tag, "rel") or "").lower() and kind in ("application/rss+xml", "application/atom+xml") and ResearchService._attr(tag, "href"):
                out["feeds"].append(urljoin(url, unescape(ResearchService._attr(tag, "href"))))
        out["tech"] = [name for name, mark in TECH.items() if mark in page]
        return out

    @staticmethod
    def _date(text: str | None) -> datetime | None:
        if not text: return None
        text = text.strip()
        try: d = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            try: d = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError: return None
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)

    @staticmethod
    def parse_feed(xml: str, url: str, now: datetime) -> list[dict]:
        """Dated posts from an RSS or Atom feed, newest first, no older than RESEARCH_MAX_AGE_DAYS."""
        # A feed has no reason to declare entities; refusing them closes the entity-expansion tricks.
        if re.search(r"<!(DOCTYPE|ENTITY)", xml, re.I): return []
        try: root = ET.fromstring(xml.encode("utf-8"))
        except ET.ParseError: return []
        posts = []
        def local(tag): return tag.rsplit("}", 1)[-1].lower()
        for item in root.iter():
            if local(item.tag) not in ("item", "entry"): continue
            fields = {local(c.tag): c for c in item}
            title = ResearchService._clean(fields["title"].text if "title" in fields else "")
            link = fields.get("link")
            href = (link.get("href") or link.text or "").strip() if link is not None else ""
            when = ResearchService._date(next((fields[k].text for k in ("pubdate", "published", "updated", "date") if k in fields and fields[k].text), None))
            if title and href and when and now - timedelta(days=settings.research_max_age_days) <= when <= now + timedelta(days=1):
                posts.append({"title": title[:300], "url": urljoin(url, href), "published_at": when})
        return sorted(posts, key=lambda p: p["published_at"], reverse=True)[:3]

    @staticmethod
    async def collect(lead: Lead, client: httpx.AsyncClient, now: datetime) -> list[dict]:
        """Facts found for one lead, not yet saved."""
        found = []
        site = ResearchService.site_for(lead)
        page = await ResearchService.fetch(client, site) if site else None
        if not page: return found
        url, text = page; home = ResearchService.parse_homepage(text, url); host = urlparse(url).hostname
        if home["description"]: found.append({"kind": "company", "text": f"{host} describes itself as: {home['description']}", "source_url": url})
        if home["tech"]: found.append({"kind": "tech", "text": f"The {host} homepage loads {', '.join(home['tech'])}.", "source_url": url})
        for feed_url in home["feeds"][:2]:
            feed = await ResearchService.fetch(client, feed_url)
            if not feed: continue
            for post in ResearchService.parse_feed(feed[1], feed[0], now):
                found.append({"kind": "post", "text": f"Published \"{post['title']}\" on {post['published_at']:%d %B %Y}.", "source_url": post["url"], "published_at": post["published_at"]})
            break
        return found

    @staticmethod
    async def research(lead: Lead, db: AsyncSession, client: httpx.AsyncClient | None = None, now: datetime | None = None) -> list[Evidence]:
        """Look the lead up and save new facts. Facts already stored are not saved twice. Returns the new rows."""
        now = now or datetime.now(timezone.utc)
        try:
            if client: found = await ResearchService.collect(lead, client, now)
            else:
                async with httpx.AsyncClient(headers={"User-Agent": "cold-email-research/1.0"}) as c: found = await ResearchService.collect(lead, c, now)
        except Exception as e: logger.warning("Research for lead %s failed: %s", lead.id, type(e).__name__); found = []
        have = {(e.kind, e.text, e.source_url) for e in await ResearchService.evidence_for(lead.id, db)}
        rows = []
        for f in found:
            if (f["kind"], f["text"], f["source_url"]) in have: continue
            row = Evidence(workspace_id=lead.workspace_id, lead_id=lead.id, kind=f["kind"], text=f["text"], source_url=f["source_url"][:1000], published_at=f.get("published_at"), found_at=now)
            db.add(row); rows.append(row); have.add((f["kind"], f["text"], f["source_url"]))
            await AuditService.record(db, lead.workspace_id, "evidence_found", lead=lead, fact=f["kind"], text=f["text"], source_url=row.source_url, published_at=f.get("published_at"))
        # Marks the lead as looked up, found or not, so the first email does not wait on a second attempt.
        lead.enrichment_data = {**(lead.enrichment_data or {}), "researched_at": now.isoformat()}
        await db.commit(); return rows

    @staticmethod
    def researched(lead: Lead) -> bool:
        return bool((lead.enrichment_data or {}).get("researched_at"))

    @staticmethod
    async def add_manual(lead: Lead, text: str, source: str, db: AsyncSession) -> Evidence:
        row = Evidence(workspace_id=lead.workspace_id, lead_id=lead.id, kind="manual", text=text.strip()[:1000], source_url=(source or "").strip()[:1000])
        db.add(row)
        await AuditService.record(db, lead.workspace_id, "evidence_added", lead=lead, text=row.text, source_url=row.source_url, by="user")
        await db.commit(); return row

    @staticmethod
    async def evidence_for(lead_id: uuid.UUID, db: AsyncSession) -> list[Evidence]:
        """A lead's facts, best first: recent posts newest first, then the user's own, then the rest."""
        rows = (await db.execute(select(Evidence).where(Evidence.lead_id == lead_id))).scalars().all()
        return sorted(rows, key=lambda e: (PREFERENCE.get(e.kind, 9), -(e.published_at or e.found_at).timestamp()))
