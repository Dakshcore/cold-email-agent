"""Set up a sending domain: say which DNS records it needs, check them with live lookups,
and optionally create them through the Cloudflare API."""
import asyncio, re
import httpx, dns.exception, dns.resolver
from app.config import settings

class DomainError(ValueError):
    """The domain or its settings cannot be used. The message is safe to show to the user."""

PROVIDERS = {
    "google": {"label": "Google Workspace", "spf_include": "_spf.google.com", "dkim_selector": "google", "mx": [(1, "smtp.google.com")],
               "dkim_help": "Google Admin console: Apps, Google Workspace, Gmail, Authenticate email. Generate a 2048-bit key for this domain and paste the TXT record value."},
    "microsoft": {"label": "Microsoft 365", "spf_include": "spf.protection.outlook.com", "dkim_selector": "selector1", "mx": [],
                  "dkim_help": "Microsoft Defender portal: Email authentication settings, DKIM. Select the domain and paste the selector1 CNAME target. Take the MX record from the Microsoft 365 admin center."},
    "custom": {"label": "Other mail provider", "spf_include": None, "dkim_selector": "default", "mx": [],
               "dkim_help": "Your mail provider shows the SPF include, the DKIM selector, the DKIM record value and the MX record for this domain."},
}
# Addresses at these domains belong to the mailbox provider. Nobody can publish DNS records for them.
FREE_MAIL = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com", "icloud.com", "aol.com", "proton.me", "protonmail.com"}
_HOST = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))+$")
_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
CORE = ("SPF", "DKIM", "DMARC", "MX")
CLOUDFLARE = "https://api.cloudflare.com/client/v4"

def _item(name, status, detail, found=None): return {"name": name, "status": status, "detail": detail, "found": found or []}

class DNSAutomation:
    @staticmethod
    def clean(domain: str) -> str:
        domain = (domain or "").strip().lower().rstrip(".")
        domain = re.sub(r"^[a-z]+://", "", domain).split("/")[0].split("@")[-1]
        if not _HOST.match(domain) or len(domain) > 253: raise DomainError(f"'{domain}' is not a domain name. Use a form like getacme.com.")
        return domain

    @staticmethod
    def validate(domain: str, primary_domain: str, provider: str, dkim_selector: str | None = None) -> dict:
        """Check the wizard's first step. Returns the cleaned values and any warnings."""
        if provider not in PROVIDERS: raise DomainError(f"Unknown mail provider '{provider}'. Use one of: {', '.join(PROVIDERS)}.")
        domain = DNSAutomation.clean(domain); primary = DNSAutomation.clean(primary_domain)
        if domain in FREE_MAIL: raise DomainError(f"{domain} belongs to a mailbox provider. Buy a domain of your own for outreach.")
        if domain == primary:
            raise DomainError(f"Do not send cold email from {primary}. If it gets a bad reputation, your normal business mail stops arriving. "
                              f"Buy a separate domain for outreach, for example {', '.join(DNSAutomation.suggest(primary)[:2])}, and point it at your website.")
        selector = (dkim_selector or PROVIDERS[provider]["dkim_selector"]).strip().lower()
        if not _LABEL.match(selector): raise DomainError(f"'{selector}' is not a valid DKIM selector.")
        warnings = []
        if domain.endswith("." + primary): warnings.append(f"{domain} is a subdomain of {primary}, so mail providers may tie its reputation to your main domain. A separate domain keeps them apart.")
        return {"domain": domain, "primary_domain": primary, "provider": provider, "dkim_selector": selector, "warnings": warnings}

    @staticmethod
    def suggest(primary: str) -> list[str]:
        """Names for a separate outreach domain. They are ideas only: nothing checks that they are free to buy."""
        name, _, tld = primary.partition(".")
        return [f"get{name}.{tld}", f"try{name}.{tld}", f"{name}hq.{tld}", f"{name}-mail.{tld}"]

    @staticmethod
    def spf_value(provider: str, spf_include: str | None) -> str | None:
        include = (spf_include or PROVIDERS[provider]["spf_include"] or "").strip()
        if not include: return None
        mechanism = include if re.match(r"^(ip4:|ip6:|a\b|mx\b|include:)", include) else f"include:{include}"
        return f"v=spf1 {mechanism} ~all"

    @staticmethod
    def records(d) -> list[dict]:
        """The DNS records this domain needs. A record with no value still has to come from the mail provider."""
        p = PROVIDERS[d.provider]; dkim = (d.dkim_value or "").strip() or None
        out = [{"purpose": "SPF", "type": "TXT", "host": "@", "name": d.domain, "value": DNSAutomation.spf_value(d.provider, d.spf_include),
                "note": "Says which servers may send for this domain. A domain may have only one SPF record."},
               {"purpose": "DKIM", "type": "TXT" if not dkim or "p=" in dkim else "CNAME", "host": f"{d.dkim_selector}._domainkey", "name": f"{d.dkim_selector}._domainkey.{d.domain}",
                "value": dkim, "note": p["dkim_help"]},
               {"purpose": "DMARC", "type": "TXT", "host": "_dmarc", "name": f"_dmarc.{d.domain}", "value": f"v=DMARC1; p=none; rua=mailto:{d.dmarc_rua}",
                "note": "Starts with p=none, which only asks for reports. Move to p=quarantine once the reports show your mail passing."}]
        out += [{"purpose": "MX", "type": "MX", "host": "@", "name": d.domain, "value": host, "priority": priority, "note": "Lets the domain receive replies and bounce reports."} for priority, host in p["mx"]]
        if not p["mx"]: out.append({"purpose": "MX", "type": "MX", "host": "@", "name": d.domain, "value": None, "priority": None, "note": "Take the MX record from your mail provider. Without it replies and bounce reports cannot arrive."})
        return out

    # ------------------------------------------------------------------ live DNS check
    @staticmethod
    def _lookup(name: str, rtype: str) -> list[str]:
        """Records of one type at one name. Empty when there are none. Raises DomainError when DNS itself cannot be reached."""
        resolver = dns.resolver.Resolver(); resolver.lifetime = 6.0
        try: answer = resolver.resolve(name, rtype)
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer): return []
        except dns.exception.DNSException as e: raise DomainError(f"DNS lookup of {name} failed: {type(e).__name__}")
        if rtype == "TXT": return [b"".join(r.strings).decode("utf-8", "replace") for r in answer]
        if rtype == "MX": return [f"{r.preference} {str(r.exchange).rstrip('.').lower()}" for r in answer]
        return [str(r).rstrip(".") for r in answer]

    @staticmethod
    def _key(record: str) -> str:
        found = re.search(r"\bp=([A-Za-z0-9+/=\s]*)", record or "")
        return re.sub(r"\s", "", found.group(1)) if found else ""

    @staticmethod
    def check(d) -> dict:
        """Look the domain up in DNS and compare it with what it should hold."""
        def safe(name, rtype):
            try: return DNSAutomation._lookup(name, rtype), None
            except DomainError as e: return [], str(e)
        items = []
        # SPF
        txt, err = safe(d.domain, "TXT"); spf = [t for t in txt if t.lower().startswith("v=spf1")]
        include = (d.spf_include or PROVIDERS[d.provider]["spf_include"] or "").removeprefix("include:")
        if err: items.append(_item("SPF", "fail", err))
        elif not spf: items.append(_item("SPF", "fail", "No SPF record found."))
        elif len(spf) > 1: items.append(_item("SPF", "fail", "Two SPF records found. Mail providers treat that as an error. Merge them into one.", spf))
        elif "+all" in spf[0].lower(): items.append(_item("SPF", "fail", "The record ends in +all, which lets anyone send as this domain.", spf))
        elif include and include.lower() not in spf[0].lower(): items.append(_item("SPF", "fail", f"The record does not include {include}, so mail from {PROVIDERS[d.provider]['label']} fails SPF.", spf))
        elif not re.search(r"[~-]all\s*$", spf[0].lower()): items.append(_item("SPF", "warn", "The record should end in ~all or -all.", spf))
        else: items.append(_item("SPF", "ok", "SPF record found and it covers your mail provider." if include else "SPF record found.", spf))
        # DKIM
        name = f"{d.dkim_selector}._domainkey.{d.domain}"; txt, err = safe(name, "TXT"); dkim = [t for t in txt if "p=" in t]
        wanted = DNSAutomation._key(d.dkim_value or "")
        if err: items.append(_item("DKIM", "fail", err))
        elif not dkim: items.append(_item("DKIM", "fail", f"No DKIM key found at {name}. Without DKIM, one-click unsubscribe does not count and Gmail rejects bulk mail."))
        elif not DNSAutomation._key(dkim[0]): items.append(_item("DKIM", "fail", "The DKIM record has an empty key, which means the key was revoked.", dkim))
        elif wanted and wanted != DNSAutomation._key(dkim[0]): items.append(_item("DKIM", "fail", "The published key is not the one your mail provider gave you.", dkim))
        else: items.append(_item("DKIM", "ok", f"DKIM key published at {name}.", dkim))
        # DMARC
        name = f"_dmarc.{d.domain}"; txt, err = safe(name, "TXT"); dmarc = [t for t in txt if t.lower().startswith("v=dmarc1")]
        tags = dict(part.strip().split("=", 1) for part in dmarc[0].split(";") if "=" in part) if dmarc else {}
        tags = {k.strip().lower(): v.strip() for k, v in tags.items()}
        if err: items.append(_item("DMARC", "fail", err))
        elif not dmarc: items.append(_item("DMARC", "fail", f"No DMARC record found at {name}."))
        elif len(dmarc) > 1: items.append(_item("DMARC", "fail", "Two DMARC records found. Keep one.", dmarc))
        elif tags.get("p", "").lower() not in ("none", "quarantine", "reject"): items.append(_item("DMARC", "fail", "The record has no valid policy (p=none, p=quarantine or p=reject).", dmarc))
        elif "rua" not in tags: items.append(_item("DMARC", "warn", "The record has no rua address, so no reports will be sent to you.", dmarc))
        elif tags["p"].lower() == "none": items.append(_item("DMARC", "ok", "DMARC record found with p=none (reports only). Move to p=quarantine once reports show your mail passing.", dmarc))
        else: items.append(_item("DMARC", "ok", f"DMARC record found with p={tags['p'].lower()}.", dmarc))
        # MX
        mx, err = safe(d.domain, "MX")
        # A "null MX" (an empty host name) is a domain saying it takes no mail at all.
        mx = [m for m in mx if m.split(" ", 1)[-1].strip()]
        if err: items.append(_item("MX", "fail", err))
        elif not mx: items.append(_item("MX", "fail", "No MX record. The domain cannot receive replies or bounce reports."))
        else: items.append(_item("MX", "ok", "The domain can receive mail.", mx))
        # Blocklist
        listed, err = safe(f"{d.domain}.dbl.spamhaus.org", "A")
        if err: items.append(_item("Blocklist", "warn", "The Spamhaus domain blocklist could not be checked: " + err))
        elif any(a.startswith("127.255.255.") for a in listed): items.append(_item("Blocklist", "warn", "Spamhaus refused the lookup from this network (it does that for public DNS resolvers), so the blocklist was not checked.", listed))
        elif any(a.startswith("127.0.1.") for a in listed): items.append(_item("Blocklist", "fail", "The domain is on the Spamhaus domain blocklist. Mail from it will be rejected or filed as spam.", listed))
        else: items.append(_item("Blocklist", "ok", "Not on the Spamhaus domain blocklist."))
        if d.domain.endswith("." + d.primary_domain): items.append(_item("Separate domain", "warn", f"{d.domain} is a subdomain of {d.primary_domain}, so its reputation may follow your main domain."))
        else: items.append(_item("Separate domain", "ok", f"{d.domain} is separate from {d.primary_domain}."))
        return {"domain": d.domain, "ready": all(i["status"] != "fail" for i in items if i["name"] in CORE), "items": items}

    @staticmethod
    async def verify(d) -> dict:
        return await asyncio.to_thread(DNSAutomation.check, d)

    # ------------------------------------------------------------------ Cloudflare
    @staticmethod
    def _txt_content(value: str) -> str:
        """A TXT value as DNS stores it: quoted, and cut into pieces of at most 255 characters (a 2048-bit DKIM key is longer)."""
        return " ".join(f'"{value[i:i + 255]}"' for i in range(0, len(value), 255))

    @staticmethod
    def _plain(content: str) -> str:
        return re.sub(r'"\s*"', "", content or "").strip().strip('"')

    @staticmethod
    async def apply_cloudflare(d, client: httpx.AsyncClient | None = None) -> dict:
        """Create the missing records in the domain's Cloudflare zone. A record that already exists
        with a different value is left alone and reported, never overwritten."""
        if not settings.cloudflare_api_token: raise DomainError("Set CLOUDFLARE_API_TOKEN (a token with DNS edit rights on the zone) to create records automatically.")
        headers = {"Authorization": f"Bearer {settings.cloudflare_api_token}", "Content-Type": "application/json"}
        own = client is None; client = client or httpx.AsyncClient(timeout=15)
        async def call(method, path, **kw):
            try: response = await client.request(method, CLOUDFLARE + path, headers=headers, **kw); body = response.json()
            except (httpx.HTTPError, ValueError) as e: raise DomainError(f"Cloudflare could not be reached: {type(e).__name__}")
            if not body.get("success"):
                errors = "; ".join(str(e.get("message", "")) for e in body.get("errors") or []) or f"HTTP {response.status_code}"
                raise DomainError(f"Cloudflare refused the request: {errors}")
            return body.get("result")
        try:
            zone = settings.cloudflare_zone_id.strip()
            if not zone:
                # The zone is the registered domain, which may be a parent of the sending domain.
                labels = d.domain.split(".")
                for i in range(len(labels) - 1):
                    found = await call("GET", "/zones", params={"name": ".".join(labels[i:])})
                    if found: zone = found[0]["id"]; break
                if not zone: raise DomainError(f"No Cloudflare zone for {d.domain} is visible to this API token.")
            results = []
            for r in DNSAutomation.records(d):
                entry = {"purpose": r["purpose"], "type": r["type"], "name": r["name"]}
                if not r["value"]: results.append({**entry, "action": "skipped", "detail": "No value yet. " + r["note"]}); continue
                try:
                    existing = await call("GET", f"/zones/{zone}/dns_records", params={"type": r["type"], "name": r["name"]}) or []
                    marker = {"SPF": "v=spf1", "DKIM": "v=dkim1", "DMARC": "v=dmarc1"}.get(r["purpose"], "") if r["type"] == "TXT" else ""
                    same_kind = [e for e in existing if DNSAutomation._plain(e.get("content", "")).lower().startswith(marker)]
                    if any(DNSAutomation._plain(e.get("content", "")).rstrip(".").lower() == r["value"].lower() for e in same_kind):
                        results.append({**entry, "action": "exists", "detail": "Already in place."}); continue
                    if same_kind and r["type"] != "MX":
                        results.append({**entry, "action": "conflict", "detail": f"A different {r['purpose']} record is already there and was not changed: {DNSAutomation._plain(same_kind[0].get('content', ''))[:200]}"}); continue
                    body = {"type": r["type"], "name": r["name"], "ttl": 3600, "content": DNSAutomation._txt_content(r["value"]) if r["type"] == "TXT" else r["value"]}
                    if r["type"] == "MX": body["priority"] = r["priority"]
                    if r["type"] == "CNAME": body["proxied"] = False
                    created = await call("POST", f"/zones/{zone}/dns_records", json=body)
                    results.append({**entry, "action": "created", "detail": f"Record {created.get('id', '')} created."})
                except DomainError as e: results.append({**entry, "action": "failed", "detail": str(e)})
            return {"domain": d.domain, "zone_id": zone, "results": results}
        finally:
            if own: await client.aclose()
