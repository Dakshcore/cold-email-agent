"""Find people and their addresses from a company's own public pages, or from a list you made.

The honest limit: no LinkedIn. Its scrapers break its terms and the APIs that replaced them are gone.
For ten emails, a company's team page plus your own judgement is better than a scraper's guess.

Discovery reads a company's homepage and its about/team/people pages, and keeps any address the page
publishes, with the text around it (which usually holds the name and the title). Nothing is guessed:
an address that is not on the page is not invented. Hunter is used only when HUNTER_API_KEY is set.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from . import research

TEAM_PATHS = ("/about", "/team", "/company", "/people", "/about-us", "/leadership", "/our-team", "/contact")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
OBFUSCATED = re.compile(r"([A-Za-z0-9._%+-]+)\s*(?:\[at\]|\(at\)|\s@\s)\s*([A-Za-z0-9.-]+)\s*(?:\[dot\]|\(dot\)|\.)\s*([A-Za-z]{2,})", re.I)
# Names that are a job, not a person. Kept in the list but ranked down.
ROLE_WORDS = ("info", "hello", "sales", "contact", "support", "admin", "team", "jobs", "careers", "press", "hi", "enquiries", "office", "billing")
# Addresses that look like a person but are an image filename, a placeholder or another company's inbox.
ASSET_TLDS = {"png", "jpg", "jpeg", "gif", "svg", "webp", "ico", "css", "js", "json", "woff", "woff2",
              "ttf", "mp4", "pdf", "zip", "avif", "webmanifest"}
PLACEHOLDER_LOCALS = {"you", "yourname", "your.name", "name", "user", "username", "email", "example",
                      "firstname", "first.last", "john.doe", "jane.doe"}
PLACEHOLDER_DOMAINS = {"company.com", "example.com", "example.org", "yourcompany.com", "domain.com",
                       "email.com", "acme.com", "website.com"}
TITLES = re.compile(
    r"\b(founder|co-?founder|ceo|cto|coo|cfo|cmo|chief|president|vice president|vp|head of|director|"
    r"partner|principal|owner|manager|lead|engineer|designer|marketer|marketing|sales|growth|product|"
    r"operations|people|talent|recruit|research|analyst|scientist|architect|consultant)\b", re.I)
NAME = re.compile(r"\b([A-Z][a-z]{1,15}(?:\s+[A-Z]\.)?\s+[A-Z][a-z]{1,20})\b")


def normalise_address(value: str) -> str | None:
    value = (value or "").strip().strip(".,;:<>()[]\"'").lower()
    return value if EMAIL.fullmatch(value) else None


def guess_name(context: str) -> str:
    """The most plausible human name in a block of text, or ''."""
    for match in NAME.finditer(context or ""):
        candidate = match.group(1)
        if not any(word in candidate.lower().split() for word in ("the", "our", "about", "team", "contact", "read", "more")):
            return candidate
    return ""


def guess_title(context: str) -> str:
    match = TITLES.search(context or "")
    if not match:
        return ""
    start = max(0, match.start() - 40)
    line = re.split(r"[\n|•·,;]", context[start: match.end() + 60])[0]
    return re.sub(r"\s+", " ", line).strip(" -–—:")[:80]


def people_in(markup: str, page_url: str, domain: str, company: str = "") -> list[dict]:
    """Every address the page publishes, with the text around it. Pure function: no network."""
    text = research.text_of(markup)
    found: dict[str, dict] = {}
    for match in list(EMAIL.finditer(markup)) + list(EMAIL.finditer(text)):
        address = normalise_address(match.group(0))
        if not address:
            continue
        before = text[max(0, text.rfind("\n", 0, max(0, match.start() - 1)) - 300): match.start()]
        context = re.sub(r"\s+", " ", before)[-300:]
        if address not in found:
            found[address] = {"email": address, "name": guess_name(context), "title": guess_title(context),
                              "context": context.strip(), "profile_url": page_url, "company": company, "domain": domain}
    for match in OBFUSCATED.finditer(text):
        address = normalise_address(f"{match.group(1)}@{match.group(2)}.{match.group(3)}")
        if address and address not in found:
            context = text[max(0, match.start() - 200): match.end() + 80]
            found[address] = {"email": address, "name": guess_name(context), "title": guess_title(context),
                              "context": re.sub(r"\s+", " ", context).strip(), "profile_url": page_url,
                              "company": company, "domain": domain}
    return list(found.values())


def is_role_address(email: str) -> bool:
    return email.split("@", 1)[0].lower() in ROLE_WORDS


def plausible(address: str, domain: str) -> bool:
    """True when this is a real address at this company, not an asset name, a placeholder or a
    different company's inbox. Discovery keeps only these; a CSV or Hunter may say otherwise."""
    local, _, host = address.partition("@")
    if not local or not host:
        return False
    if local.lower() in PLACEHOLDER_LOCALS or host.lower() in PLACEHOLDER_DOMAINS:
        return False
    if host.rsplit(".", 1)[-1].lower() in ASSET_TLDS:
        return False
    domain = domain.lower().removeprefix("www.")
    return host == domain or host.endswith("." + domain)


def discover(domain: str, client=None, max_people: int = 20) -> list[dict]:
    """Read one company's public pages and return the people it publishes."""
    domain = domain.strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
    homepage = research.fetch(f"https://{domain}", client)
    if not homepage:
        return []
    final, markup = homepage
    info = research.meta_of(markup, final)
    company = info["title"].split("|")[0].split("—")[0].strip()[:80] if info["title"] else domain
    pages = [final]
    links = re.findall(r"""href=["']([^"']+)["']""", markup, re.I)
    for link in links:
        path = link.lower().rstrip("/")
        if any(path.endswith(p) or path.startswith(p) for p in TEAM_PATHS) and link not in pages:
            pages.append(research.urljoin(final, link) if not link.startswith("http") else link)
        if len(pages) >= 4:
            break
    out: dict[str, dict] = {}
    for page in pages[:4]:
        got = research.fetch(page, client) if page != final else (final, markup)
        if not got:
            continue
        for person in people_in(got[1], got[0], domain, company):
            if plausible(person["email"], domain):
                out.setdefault(person["email"], person)
    people = list(out.values())
    # Real people before role inboxes, then by how much the page says about them.
    people.sort(key=lambda p: (is_role_address(p["email"]), not p["title"], -len(p["context"])))
    return people[:max_people]


def from_hunter(domain: str, key: str, limit: int = 10) -> list[dict]:
    """Hunter's domain search: names, titles, addresses and confidence for one company."""
    import httpx

    try:
        response = httpx.get("https://api.hunter.io/v2/domain-search", params={"domain": domain, "limit": limit, "api_key": key}, timeout=20)
        data = response.json().get("data") or {}
    except Exception:
        return []
    out = []
    for person in data.get("emails") or []:
        address = normalise_address(person.get("value"))
        if not address:
            continue
        out.append({"email": address, "name": " ".join(x for x in (person.get("first_name"), person.get("last_name")) if x),
                    "title": person.get("position") or "", "context": f"Hunter confidence {person.get('confidence', '?')}%",
                    "profile_url": person.get("linkedin") or "", "company": data.get("organization") or domain,
                    "domain": domain, "verified": (person.get("confidence") or 0) >= 90, "source": "hunter"})
    return out


def from_csv(path: Path) -> list[dict]:
    """Your own list. Needs an email column; name, title, company, website and note are used if present."""
    rows = list(csv.DictReader(Path(path).read_text(encoding="utf-8-sig").splitlines()))
    out = []
    for row in rows:
        lowered = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        address = normalise_address(lowered.get("email", ""))
        if not address:
            continue
        out.append({"email": address, "name": lowered.get("name", ""), "title": lowered.get("title", ""),
                    "company": lowered.get("company", ""), "website": lowered.get("website", ""),
                    "profile_url": lowered.get("linkedin", "") or lowered.get("profile_url", ""),
                    "note": lowered.get("note", ""), "note_url": lowered.get("note_url", ""),
                    "domain": address.rsplit("@", 1)[-1], "context": lowered.get("note", ""), "source": "csv"})
    return out
