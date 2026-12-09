"""Which country's rules apply to emailing a lead, and whether they allow it.

This is a rule set written from the sources named on each rule, not legal advice. Check it with a lawyer
for the countries you send to. A country without a rule set is refused unless UNLISTED_COUNTRY_RULE says
otherwise, and a lead whose country cannot be worked out is refused unless DEFAULT_COUNTRY is set.

Every send is checked again at send time. The verdict is also saved on the lead (legal_basis, send_block)
so campaigns skip refused leads instead of retrying them."""
import html, importlib.resources
from dataclasses import dataclass
from functools import lru_cache
from app.config import settings

@dataclass(frozen=True)
class Rule:
    country: str
    law: str
    # How a lead may be emailed without recorded consent:
    #   opt_out      anyone, as long as they can opt out (US)
    #   corporate    only corporate subscribers: companies, LLPs, public bodies (UK)
    #   published    the address is conspicuously published and the email is about their role (Canada, Australia)
    #   role         the email is about the person's job (France)
    #   consent      never: recorded consent is needed (Germany, Austria, Netherlands)
    basis: str
    # Most business days the law allows before an opt-out must take effect. None when the law names no number.
    # Opt-outs here take effect at once; the number is shown in the audit export for reference.
    opt_out_days: int | None
    # Must the email say it is an advertisement or solicitation?
    say_solicitation: bool
    source: str
    # True when the rule was checked against a regulator or statute text, False when only against a secondary source.
    primary: bool

RULES = {r.country: r for r in (
    Rule("US", "CAN-SPAM Act, 15 U.S.C. 7704", "opt_out", 10, True, "https://www.law.cornell.edu/uscode/text/15/7704", True),
    Rule("GB", "PECR regulation 22", "corporate", None, False,
         "https://ico.org.uk/for-organisations/direct-marketing-and-privacy-and-electronic-communications/business-to-business-marketing/", True),
    Rule("DE", "UWG section 7(2) no. 2", "consent", None, False, "https://www.gesetze-im-internet.de/uwg_2004/__7.html", True),
    Rule("CA", "CASL sections 10(9)(b) and 11(3)", "published", 10, False, "https://laws-lois.justice.gc.ca/eng/acts/E-1.6/page-2.html", True),
    Rule("AU", "Spam Act 2003, Schedule 2 clause 4", "published", 5, False, "https://www.acma.gov.au/avoid-sending-spam", True),
    Rule("FR", "CNIL guidance on B2B prospecting", "role", None, False,
         "https://www.cnil.fr/fr/la-prospection-commerciale-par-courrier-electronique-sms-mms-et-automate-dappel", False),
    Rule("AT", "TKG 2021 section 174(3)", "consent", None, False, "https://sellsuccessfully.io/blog/cold-email-gdpr-europe/", False),
    Rule("NL", "Telecommunicatiewet article 11.7", "consent", None, False, "https://sellsuccessfully.io/blog/cold-email-gdpr-europe/", False),
)}

# Country-code domains that are mostly used as generic names, so they say nothing about where someone is.
_GENERIC_CC = {"io", "co", "ai", "me", "tv", "ly", "gg", "fm", "am", "to", "sh", "so", "is"}
_TLD_COUNTRY = {"uk": "GB"}

@lru_cache
def _zone_countries() -> dict[str, str]:
    """IANA timezone name to country code, from the zone.tab file that ships with tzdata."""
    table = importlib.resources.files("tzdata").joinpath("zoneinfo", "zone.tab").read_text(encoding="utf-8")
    out = {}
    for line in table.splitlines():
        if line and not line.startswith("#"):
            parts = line.split("\t")
            if len(parts) >= 3: out[parts[2]] = parts[0]
    return out

def country_for(lead) -> tuple[str | None, str | None]:
    """The lead's country and how it was found: import, email domain, timezone or default."""
    given = (getattr(lead, "country", None) or "").strip().upper()
    if len(given) == 2 and getattr(lead, "country_from", None) in (None, "import"): return given, "import"
    domain = (lead.email or "").rsplit("@", 1)[-1].lower().rstrip(".")
    tld = domain.rsplit(".", 1)[-1] if "." in domain else ""
    if tld in _TLD_COUNTRY: return _TLD_COUNTRY[tld], "email domain"
    if len(tld) == 2 and tld.isalpha() and tld not in _GENERIC_CC: return tld.upper(), "email domain"
    zone = _zone_countries().get(getattr(lead, "timezone", None) or "")
    if zone: return zone, "timezone"
    default = settings.default_country.strip().upper()
    if len(default) == 2: return default, "default"
    return None, None

@dataclass
class Verdict:
    allowed: bool
    country: str | None
    country_from: str | None
    basis: str | None      # the basis the email goes out on: consent, opt_out, corporate, published, role
    reason: str | None     # why it is refused
    rule: Rule | None

def decide(lead) -> Verdict:
    """May this lead be sent a cold email under the rules of their country?"""
    country, found = country_for(lead)
    rule = RULES.get(country) if country else None
    def no(reason): return Verdict(False, country, found, None, reason, rule)
    def yes(basis): return Verdict(True, country, found, basis, None, rule)
    # Recorded consent is enough everywhere.
    if getattr(lead, "consent_at", None) and getattr(lead, "consent_source", None): return yes("consent")
    if not country: return no("Country unknown. Add a country column to the import, or set DEFAULT_COUNTRY.")
    if not rule:
        if settings.unlisted_country_rule == "opt_out": return yes("opt_out")
        return no(f"No rule set for {country}. Record consent, or set UNLISTED_COUNTRY_RULE=opt_out if you have checked the law there.")
    if rule.basis == "opt_out": return yes("opt_out")
    if rule.basis == "corporate":
        if getattr(lead, "subscriber_type", None) == "corporate": return yes("corporate")
        return no(f"{rule.law}: only corporate subscribers (a company, LLP or public body) may be emailed without consent. "
                  "Set subscriber_type to corporate if this is one; sole traders and partnerships need consent.")
    if rule.basis == "published":
        if getattr(lead, "address_source", None) and getattr(lead, "title", None): return yes("published")
        return no(f"{rule.law}: without consent the address must be published (record where in address_source) "
                  "and the email must concern their role (a job title is needed).")
    if rule.basis == "role":
        if getattr(lead, "title", None): return yes("role")
        return no(f"{rule.law}: without consent the email must concern the person's job, and this lead has no job title.")
    return no(f"{rule.law}: email marketing needs the recipient's prior consent. Record it in consent_at and consent_source.")

def apply(lead) -> Verdict:
    """Decide and save the verdict on the lead (the caller commits)."""
    v = decide(lead)
    if v.country and getattr(lead, "country_from", None) != "import": lead.country = v.country; lead.country_from = v.country_from
    lead.legal_basis = v.basis; lead.send_block = v.reason[:500] if v.reason else None
    return v

def footer_lines(lead, verdict: Verdict, company_name: str) -> list[str]:
    """The sentences that say why this person got the email, in the wording their country's rule needs. HTML-escaped."""
    e = html.escape; lines = []
    if verdict.rule and verdict.rule.say_solicitation and verdict.basis != "consent":
        lines.append(f"This email is a business solicitation from {e(company_name)}.")
    if verdict.basis == "consent" and lead.consent_at:
        lines.append(f"You are getting this because you agreed on {lead.consent_at:%d %B %Y} to hear from {e(company_name)}.")
    elif verdict.basis == "corporate":
        lines.append(f"Sent to your business address because of your role{' at ' + e(lead.company) if lead.company else ''}.")
    elif verdict.basis == "published":
        lines.append(f"Sent because your address is published at {e(lead.address_source)} and this concerns your role as {e(lead.title)}.")
    elif verdict.basis == "role":
        lines.append(f"Sent because this concerns your role as {e(lead.title)}.")
    return lines
