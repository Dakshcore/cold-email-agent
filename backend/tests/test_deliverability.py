"""Tier 2: bounce classes and the soft-bounce ladder, the warmup ramp, health and throttle,
DMARC reports, and the sending-domain checks."""
import asyncio, email, gzip, io, json, uuid, zipfile
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
import httpx, pytest

from app.config import settings
from app.models.lead import LeadStatus
from app.services import bounce
from app.services.bounce import HARD, SOFT, apply_bounce, classify_report, classify_smtp, classify_status
from app.services.compliance_service import ComplianceService
from app.services.deliverability_service import DeliverabilityService, DmarcError, MIN_THROTTLE
from app.services.dns_automation import DNSAutomation, DomainError
from app.services.mailbox_service import MailboxService
from app.services.warmup_service import WarmupService

NOW = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)  # a Wednesday


# --- bounce classes
@pytest.mark.parametrize("status,kind", [("5.1.1", HARD), ("5.1.10", HARD), ("5.4.4", HARD), ("4.2.2", SOFT), ("4.4.1", SOFT),
                                         ("5.2.2", SOFT), ("5.3.4", SOFT), ("5.7.1", SOFT), ("2.0.0", None), ("", None)])
def test_status_codes_are_sorted_into_hard_and_soft(status, kind):
    assert classify_status(status) == kind

def test_a_refusal_while_sending_is_only_hard_when_the_address_is_dead():
    assert classify_smtp(550, b"5.1.1 The email account that you tried to reach does not exist") == HARD
    assert classify_smtp(550, "No such user here") == HARD
    # Greylisting, a full mailbox and a policy block all say "maybe later".
    assert classify_smtp(450, b"4.7.1 Greylisted, try again in 5 minutes") == SOFT
    assert classify_smtp(452, "Too many recipients") == SOFT
    assert classify_smtp(552, "Mailbox full") == SOFT
    assert classify_smtp(550, b"5.7.1 Message rejected due to local policy") == SOFT

def _dsn(action, status, original="message/rfc822"):
    raw = ("From: MAILER-DAEMON@mail.example.com\nTo: sender@example.com\nSubject: Undelivered Mail Returned to Sender\n"
           'MIME-Version: 1.0\nContent-Type: multipart/report; report-type=delivery-status; boundary="B"\n\n'
           "--B\nContent-Type: text/plain\n\nThis is the mail system.\n\n"
           f"--B\nContent-Type: message/delivery-status\n\nReporting-MTA: dns; mail.example.com\n\nFinal-Recipient: rfc822; nobody@example.com\nAction: {action}\nStatus: {status}\n\n")
    if original: raw += f"--B\nContent-Type: {original}\n\nMessage-ID: <abc123@coldemail.local>\nSubject: Hi\n\nBody\n\n"
    return email.message_from_string(raw + "--B--\n")

def test_bounce_reports_carry_their_kind():
    assert classify_report(_dsn("failed", "5.1.1")) == (HARD, ["<abc123@coldemail.local>"])
    assert classify_report(_dsn("failed", "4.2.2")) == (SOFT, ["<abc123@coldemail.local>"])
    assert classify_report(_dsn("failed", "5.2.2")) == (SOFT, ["<abc123@coldemail.local>"])
    # Some servers return only the headers of the original.
    assert classify_report(_dsn("failed", "5.1.1", "text/rfc822-headers")) == (HARD, ["<abc123@coldemail.local>"])

def test_delay_notices_receipts_and_ordinary_mail_are_not_bounces():
    assert classify_report(_dsn("delayed", "4.4.1")) == (None, [])
    assert classify_report(_dsn("delivered", "2.0.0")) == (None, [])
    assert classify_report(email.message_from_string("From: a@b.com\nSubject: Re: Hi\n\n550 is my house number <abc123@coldemail.local>")) == (None, [])

def test_a_plain_bounce_message_without_a_standard_report_is_still_read():
    def plain(subject, body): return email.message_from_string(f"From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>\nSubject: {subject}\n\n{body}")
    body = "Your message wasn't delivered.\n\n{}\n\nMessage-ID: <abc123@coldemail.local>\n"
    assert classify_report(plain("Delivery Status Notification (Failure)", body.format("550 5.1.1 The email account does not exist"))) == (HARD, ["<abc123@coldemail.local>"])
    assert classify_report(plain("Delivery Status Notification (Failure)", body.format("452 4.2.2 The recipient's inbox is out of storage space"))) == (SOFT, ["<abc123@coldemail.local>"])
    assert classify_report(plain("Delivery Status Notification (Delay)", body.format("421 4.4.1 will retry"))) == (None, [])
    # Without the id of one of our emails there is nothing to tie it to.
    assert classify_report(plain("Delivery Status Notification (Failure)", "550 5.1.1 unknown user")) == (None, [])


# --- the ladder
@pytest.fixture
def stopped(monkeypatch):
    calls = []
    async def stop(lead_id, db): calls.append(lead_id)
    monkeypatch.setattr(ComplianceService, "stop_sequences", stop)
    async def nothing(*a, **k): return None
    from app.services.audit import AuditService
    from app.services.suppression import SuppressionService
    monkeypatch.setattr(AuditService, "record", nothing); monkeypatch.setattr(SuppressionService, "add", nothing)
    return calls

def test_three_soft_bounces_suppress_a_lead_and_not_before(stopped):
    lead = NS(id=uuid.uuid4(), workspace_id=uuid.uuid4(), email='x@acme.io', soft_bounces=0, status=LeadStatus.CONTACTED)
    assert asyncio.run(apply_bounce(lead, SOFT, None)) is False
    assert asyncio.run(apply_bounce(lead, SOFT, None)) is False
    assert (lead.soft_bounces, lead.status, stopped) == (2, LeadStatus.CONTACTED, [])
    assert asyncio.run(apply_bounce(lead, SOFT, None)) is True
    assert (lead.soft_bounces, lead.status, stopped) == (bounce.SOFT_BOUNCE_LIMIT, LeadStatus.BOUNCED, [lead.id])

def test_one_hard_bounce_suppresses_at_once_and_keeps_an_opt_out(stopped):
    lead = NS(id=uuid.uuid4(), workspace_id=uuid.uuid4(), email='x@acme.io', soft_bounces=0, status=LeadStatus.CONTACTED)
    assert asyncio.run(apply_bounce(lead, HARD, None)) is True
    assert (lead.status, lead.soft_bounces, stopped) == (LeadStatus.BOUNCED, 0, [lead.id])
    gone = NS(id=uuid.uuid4(), workspace_id=uuid.uuid4(), email='y@acme.io', soft_bounces=0, status=LeadStatus.UNSUBSCRIBED)
    asyncio.run(apply_bounce(gone, HARD, None)); assert gone.status == LeadStatus.UNSUBSCRIBED


# --- warmup ramp and the daily allowance
def box(**kw):
    base = dict(id=uuid.uuid4(), email="a@getacme.com", daily_limit=50, warmup_enabled=True, warmup_started_at=NOW, throttle=1.0, sent_today=0)
    base.update(kw); return NS(**base)

def test_the_ramp_starts_small_grows_a_fifth_a_day_and_stops_at_the_cap():
    assert [MailboxService.ramp_limit(d, 50) for d in (0, 1, 2, 3, 7)] == [5, 6, 7, 9, 18]
    assert all(MailboxService.ramp_limit(d + 1, 50) >= MailboxService.ramp_limit(d, 50) for d in range(40))
    assert MailboxService.ramp_limit(12, 50) == 45 and MailboxService.ramp_limit(13, 50) == 50 and MailboxService.ramp_limit(200, 50) == 50
    assert MailboxService.ramp_limit(3, 4) == 4

def test_todays_allowance_follows_the_ramp_and_the_throttle():
    assert MailboxService.effective_limit(box(), NOW) == 5
    assert MailboxService.effective_limit(box(), NOW + timedelta(days=7, hours=1)) == 18
    assert MailboxService.effective_limit(box(warmup_enabled=False), NOW) == 50
    assert MailboxService.effective_limit(box(warmup_enabled=False, throttle=0.5), NOW) == 25
    assert MailboxService.effective_limit(box(warmup_enabled=False, throttle=0.25), NOW) == 12
    # A throttled mailbox on day one still gets one email, so it can show it has recovered.
    assert MailboxService.effective_limit(box(throttle=0.1), NOW) == 1
    assert MailboxService.effective_limit(box(warmup_enabled=False, throttle=None), NOW) == 50

def test_warmup_volume_has_its_own_ceiling():
    assert WarmupService.target(box(), NOW) == 5
    assert WarmupService.target(box(), NOW + timedelta(days=30)) == settings.warmup_max_per_day == 20

def test_warmup_only_runs_in_business_hours_on_weekdays(monkeypatch):
    assert WarmupService.ticks_left(NOW) == 42                                   # 10:00, seven hours of ten-minute runs left
    assert WarmupService.ticks_left(NOW.replace(hour=16, minute=55)) == 1
    assert WarmupService.ticks_left(NOW.replace(hour=17)) == 0 and WarmupService.ticks_left(NOW.replace(hour=8, minute=59)) == 0
    assert WarmupService.ticks_left(NOW + timedelta(days=3)) == 0                # Saturday
    monkeypatch.setattr(settings, "warmup_timezone", "Asia/Kolkata")
    assert WarmupService.ticks_left(NOW.replace(hour=4)) == 45                   # 09:30 in India
    assert WarmupService.ticks_left(NOW.replace(hour=12)) == 0                   # 17:30 in India

def test_send_times_are_spread_by_chance_over_the_day():
    """With 5 left to send and 42 runs left, a run sends when the dice fall under 5/42."""
    class Rng:
        def __init__(self, value): self.value = value
        def random(self): return self.value
    class Result:
        def __init__(self, rows): self.rows = rows
        def scalars(self): return self
        def all(self): return self.rows
    class Db:
        async def execute(self, _): return Result([box()])
        async def rollback(self): pass
    sent = []
    async def send_one(mailbox, db, rng): sent.append(mailbox.email); return True
    async def none_sent(mailbox, db, now): return 0
    old = WarmupService.send_one, WarmupService.sent_today
    WarmupService.send_one, WarmupService.sent_today = staticmethod(send_one), staticmethod(none_sent)
    try:
        assert asyncio.run(WarmupService.tick(Db(), NOW, Rng(0.5))) == {"sent": 0}
        assert asyncio.run(WarmupService.tick(Db(), NOW, Rng(0.1))) == {"sent": 1}
        assert asyncio.run(WarmupService.tick(Db(), NOW + timedelta(days=3), Rng(0.0))) == {"sent": 0, "reason": "outside warmup hours"}
    finally: WarmupService.send_one, WarmupService.sent_today = old
    assert sent == ["a@getacme.com"]

def test_the_junk_folder_is_found_by_flag_or_by_name():
    class Imap:
        def __init__(self, lines): self.lines = lines
        def list(self): return "OK", self.lines
    assert WarmupService._junk_folder(Imap([b'(\\HasNoChildren) "." INBOX', b'(\\HasNoChildren \\Junk) "." "Bulk"'])) == "Bulk"
    assert WarmupService._junk_folder(Imap([b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren) "/" "[Gmail]/Spam"'])) == "[Gmail]/Spam"
    assert WarmupService._junk_folder(Imap([b'(\\HasNoChildren) "." INBOX'])) is None


# --- health and throttle
def stats(**kw):
    base = dict(attempts=100, delivered=100, bounces=0, bounce_rate=0.0, open_rate=40.0, placements_checked=10, spam=0, spam_rate=0.0)
    base.update(kw); return base

def test_a_bounce_rate_over_three_percent_pauses_the_warmup_and_cuts_volume():
    throttle, reason, state = DeliverabilityService.decide(1.0, stats(bounces=4, delivered=96, bounce_rate=4.0))
    assert (throttle, state) == (MIN_THROTTLE, "bouncing") and reason == "Bounce rate 4.0% is over 3.0%"
    # Exactly at the limit is still fine, and one bounce in ten emails is too small a sample to act on.
    assert DeliverabilityService.decide(1.0, stats(bounces=3, bounce_rate=3.0)) == (1.0, None, "healthy")
    assert DeliverabilityService.decide(1.0, stats(attempts=10, delivered=9, bounces=1, bounce_rate=10.0)) == (1.0, None, "healthy")

def test_a_low_open_rate_halves_volume_each_day_down_to_a_quarter():
    low = stats(open_rate=14.9)
    assert DeliverabilityService.decide(1.0, low) == (0.5, None, "low open rate")
    assert DeliverabilityService.decide(0.5, low) == (0.25, None, "low open rate")
    assert DeliverabilityService.decide(0.25, low) == (0.25, None, "low open rate")
    assert DeliverabilityService.decide(1.0, stats(open_rate=15.0)) == (1.0, None, "healthy")
    # Too few emails to call it a rate.
    assert DeliverabilityService.decide(1.0, stats(attempts=19, delivered=19, open_rate=0.0)) == (1.0, None, "healthy")

def test_a_healthy_mailbox_climbs_back_to_full_volume():
    seen = []; throttle = 0.25
    for _ in range(8): throttle = DeliverabilityService.decide(throttle, stats())[0]; seen.append(throttle)
    assert seen[:3] == [0.31, 0.39, 0.49] and seen[-1] == 1.0 and max(seen) == 1.0

def test_warmup_mail_landing_in_spam_slows_the_mailbox():
    assert DeliverabilityService.decide(1.0, stats(spam=3, spam_rate=30.0)) == (0.5, None, "landing in spam")
    assert DeliverabilityService.decide(1.0, stats(placements_checked=4, spam=4, spam_rate=100.0)) == (1.0, None, "healthy")

def test_the_health_score_comes_from_the_signals():
    assert DeliverabilityService.score(stats()) == 100.0
    assert DeliverabilityService.score(stats(bounce_rate=2.0)) == 80.0
    assert DeliverabilityService.score(stats(bounce_rate=9.0)) == 50.0
    assert DeliverabilityService.score(stats(spam_rate=30.0)) == 82.0
    assert DeliverabilityService.score(stats(open_rate=10.0)) == 80.0
    assert DeliverabilityService.score(stats(bounce_rate=9.0, spam_rate=100.0, open_rate=0.0)) == 0.0
    assert DeliverabilityService.score(stats(attempts=0, delivered=0, placements_checked=0, open_rate=0.0)) == 100.0


# --- DMARC aggregate reports
REPORT = b"""<?xml version="1.0" encoding="UTF-8" ?>
<feedback xmlns="urn:ietf:params:xml:ns:dmarc-2.0">
  <report_metadata><org_name>google.com</org_name><email>noreply-dmarc-support@google.com</email><report_id>1234567890</report_id>
    <date_range><begin>1764547200</begin><end>1764633599</end></date_range></report_metadata>
  <policy_published><domain>GetAcme.com</domain><adkim>r</adkim><aspf>r</aspf><p>none</p></policy_published>
  <record><row><source_ip>209.85.220.41</source_ip><count>40</count><policy_evaluated><disposition>none</disposition><dkim>pass</dkim><spf>pass</spf></policy_evaluated></row>
    <identifiers><header_from>getacme.com</header_from></identifiers></record>
  <record><row><source_ip>203.0.113.9</source_ip><count>7</count><policy_evaluated><disposition>none</disposition><dkim>fail</dkim><spf>pass</spf></policy_evaluated></row>
    <identifiers><header_from>getacme.com</header_from></identifiers></record>
  <record><row><source_ip>198.51.100.4</source_ip><count>3</count><policy_evaluated><disposition>none</disposition><dkim>fail</dkim><spf>fail</spf></policy_evaluated></row>
    <identifiers><header_from>getacme.com</header_from></identifiers></record>
</feedback>"""

def test_a_dmarc_report_is_read_in_all_three_formats():
    zipped = io.BytesIO()
    with zipfile.ZipFile(zipped, "w") as z: z.writestr("google.com!getacme.com!1764547200!1764633599.xml", REPORT)
    for data in (REPORT, gzip.compress(REPORT), zipped.getvalue()):
        r = DeliverabilityService.parse_dmarc(data)
        assert (r["domain"], r["org_name"], r["report_id"]) == ("getacme.com", "google.com", "1234567890")
        # DMARC passes when either check passes, so only the last row counts as a failure.
        assert (r["total"], r["passed"], r["failed"], len(r["rows"])) == (50, 47, 3, 3)
        assert r["date_begin"] == datetime(2025, 12, 1, tzinfo=timezone.utc) and r["rows"][2]["source_ip"] == "198.51.100.4"

@pytest.mark.parametrize("data", [b"not xml", b"<feedback></feedback>", b"<html><body>hi</body></html>", b"PK\x03\x04broken", b"\x1f\x8bbroken",
                                  b'<!DOCTYPE feedback [<!ENTITY x "y">]>' + REPORT, b"x" * (5 * 1024 * 1024 + 1)],
                         ids=["not-xml", "empty-feedback", "html", "bad-zip", "bad-gzip", "doctype", "too-large"])
def test_anything_else_is_refused(data):
    with pytest.raises(DmarcError): DeliverabilityService.parse_dmarc(data)


# --- the sending-domain wizard
def domain(**kw):
    base = dict(domain="getacme.com", primary_domain="acme.com", provider="google", dkim_selector="google", dkim_value="v=DKIM1; k=rsa; p=MIIBIjANBgkq", spf_include=None, dmarc_rua="dmarc@getacme.com")
    base.update(kw); return NS(**base)

def test_the_primary_domain_and_free_mail_are_refused():
    with pytest.raises(DomainError, match="Do not send cold email from acme.com"): DNSAutomation.validate("acme.com", "acme.com", "google")
    with pytest.raises(DomainError, match="Do not send cold email from acme.com"): DNSAutomation.validate("https://ACME.com/", "acme.com", "google")
    with pytest.raises(DomainError, match="mailbox provider"): DNSAutomation.validate("gmail.com", "acme.com", "google")
    with pytest.raises(DomainError, match="not a domain name"): DNSAutomation.validate("not a domain", "acme.com", "google")
    with pytest.raises(DomainError, match="Unknown mail provider"): DNSAutomation.validate("getacme.com", "acme.com", "sendgrid")
    with pytest.raises(DomainError, match="DKIM selector"): DNSAutomation.validate("getacme.com", "acme.com", "google", "bad selector")

def test_a_separate_domain_is_accepted_and_a_subdomain_gets_a_warning():
    ok = DNSAutomation.validate(" GetAcme.com. ", "Acme.com", "google")
    assert ok == {"domain": "getacme.com", "primary_domain": "acme.com", "provider": "google", "dkim_selector": "google", "warnings": []}
    assert "subdomain" in DNSAutomation.validate("mail.acme.com", "acme.com", "microsoft")["warnings"][0]
    assert DNSAutomation.suggest("acme.com")[:2] == ["getacme.com", "tryacme.com"]

def test_the_records_to_publish():
    r = {x["purpose"]: x for x in DNSAutomation.records(domain())}
    assert (r["SPF"]["type"], r["SPF"]["name"], r["SPF"]["value"]) == ("TXT", "getacme.com", "v=spf1 include:_spf.google.com ~all")
    assert (r["DKIM"]["type"], r["DKIM"]["name"], r["DKIM"]["value"]) == ("TXT", "google._domainkey.getacme.com", "v=DKIM1; k=rsa; p=MIIBIjANBgkq")
    assert (r["DMARC"]["name"], r["DMARC"]["value"]) == ("_dmarc.getacme.com", "v=DMARC1; p=none; rua=mailto:dmarc@getacme.com")
    assert (r["MX"]["value"], r["MX"]["priority"]) == ("smtp.google.com", 1)
    # Microsoft gives DKIM as a CNAME, and a custom provider's values are not known until the user pastes them.
    ms = {x["purpose"]: x for x in DNSAutomation.records(domain(provider="microsoft", dkim_selector="selector1", dkim_value="selector1-getacme-com._domainkey.acme.onmicrosoft.com"))}
    assert ms["DKIM"]["type"] == "CNAME" and ms["SPF"]["value"] == "v=spf1 include:spf.protection.outlook.com ~all" and ms["MX"]["value"] is None
    custom = {x["purpose"]: x for x in DNSAutomation.records(domain(provider="custom", dkim_selector="default", dkim_value=None))}
    assert custom["SPF"]["value"] is None and custom["DKIM"]["value"] is None
    assert DNSAutomation.spf_value("custom", "ip4:203.0.113.5") == "v=spf1 ip4:203.0.113.5 ~all"

GOOD = {("getacme.com", "TXT"): ["google-site-verification=abc", "v=spf1 include:_spf.google.com ~all"],
        ("google._domainkey.getacme.com", "TXT"): ["v=DKIM1; k=rsa; p=MIIBIjANBgkq"],
        ("_dmarc.getacme.com", "TXT"): ["v=DMARC1; p=none; rua=mailto:dmarc@getacme.com"],
        ("getacme.com", "MX"): ["1 smtp.google.com"]}

def check(monkeypatch, zone, d=None):
    def lookup(name, rtype):
        found = zone.get((name, rtype), [])
        if isinstance(found, Exception): raise found
        return found
    monkeypatch.setattr(DNSAutomation, "_lookup", staticmethod(lookup))
    out = DNSAutomation.check(d or domain()); return out, {i["name"]: i for i in out["items"]}

def test_a_fully_set_up_domain_is_all_green(monkeypatch):
    out, items = check(monkeypatch, GOOD)
    assert out["ready"] is True and [(i["name"], i["status"]) for i in out["items"]] == [("SPF", "ok"), ("DKIM", "ok"), ("DMARC", "ok"), ("MX", "ok"), ("Blocklist", "ok"), ("Separate domain", "ok")]
    assert items["SPF"]["found"] == ["v=spf1 include:_spf.google.com ~all"]

def test_a_domain_with_nothing_published_is_all_red(monkeypatch):
    out, items = check(monkeypatch, {})
    assert out["ready"] is False and [items[n]["status"] for n in ("SPF", "DKIM", "DMARC", "MX")] == ["fail"] * 4

@pytest.mark.parametrize("key,value,item,status,words", [
    (("getacme.com", "TXT"), ["v=spf1 include:_spf.google.com ~all", "v=spf1 include:other.example ~all"], "SPF", "fail", "Two SPF records"),
    (("getacme.com", "TXT"), ["v=spf1 include:mailgun.org ~all"], "SPF", "fail", "does not include _spf.google.com"),
    (("getacme.com", "TXT"), ["v=spf1 include:_spf.google.com +all"], "SPF", "fail", "lets anyone send"),
    (("getacme.com", "TXT"), ["v=spf1 include:_spf.google.com ?all"], "SPF", "warn", "should end in"),
    (("google._domainkey.getacme.com", "TXT"), ["v=DKIM1; k=rsa; p=SOMEOTHERKEY"], "DKIM", "fail", "not the one your mail provider gave you"),
    (("google._domainkey.getacme.com", "TXT"), ["v=DKIM1; p="], "DKIM", "fail", "revoked"),
    (("_dmarc.getacme.com", "TXT"), ["v=DMARC1; p=sometimes"], "DMARC", "fail", "no valid policy"),
    (("_dmarc.getacme.com", "TXT"), ["v=DMARC1; p=reject"], "DMARC", "warn", "no rua address"),
    (("getacme.com.dbl.spamhaus.org", "A"), ["127.0.1.2"], "Blocklist", "fail", "on the Spamhaus domain blocklist"),
    (("getacme.com.dbl.spamhaus.org", "A"), ["127.255.255.254"], "Blocklist", "warn", "was not checked"),
    (("getacme.com", "MX"), DomainError("DNS lookup of getacme.com failed: LifetimeTimeout"), "MX", "fail", "LifetimeTimeout"),
    (("getacme.com", "MX"), ["0 "], "MX", "fail", "No MX record"),  # a null MX: the domain says it takes no mail
])
def test_each_wrong_record_is_named(monkeypatch, key, value, item, status, words):
    out, items = check(monkeypatch, {**GOOD, key: value})
    assert items[item]["status"] == status and words in items[item]["detail"]
    # A blocklist hit is shown in red but does not stop the DNS setup from being complete.
    assert out["ready"] is (item == "Blocklist" or status != "fail")

def test_a_long_dkim_key_split_across_strings_still_matches(monkeypatch):
    key = "A" * 392; d = domain(dkim_value=f"v=DKIM1; k=rsa; p={key}")
    out, items = check(monkeypatch, {**GOOD, ("google._domainkey.getacme.com", "TXT"): [f"v=DKIM1; k=rsa; p={key[:200]} {key[200:]}"]}, d)
    assert items["DKIM"]["status"] == "ok"
    assert DNSAutomation._txt_content("x" * 600).count('"') == 6 and DNSAutomation._plain(DNSAutomation._txt_content("x" * 600)) == "x" * 600


# --- Cloudflare
def cloudflare(existing=None, zones=None, fail_create=False):
    """A stand-in for the Cloudflare API. No request leaves the machine."""
    calls = []; existing = existing or {}
    def handler(request: httpx.Request):
        assert request.headers["authorization"] == "Bearer test-token"
        params = dict(request.url.params); calls.append((request.method, request.url.path, params, json.loads(request.content) if request.content else None))
        if request.url.path.endswith("/zones"): return httpx.Response(200, json={"success": True, "result": [{"id": "zone1"}] if params["name"] in (zones or ["getacme.com"]) else []})
        if request.method == "GET": return httpx.Response(200, json={"success": True, "result": [{"content": c} for c in existing.get((params["type"], params["name"]), [])]})
        if fail_create: return httpx.Response(403, json={"success": False, "errors": [{"message": "Authentication error"}]})
        return httpx.Response(200, json={"success": True, "result": {"id": f"rec{len(calls)}"}})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), calls

def apply(monkeypatch, d=None, **kw):
    monkeypatch.setattr(settings, "cloudflare_api_token", "test-token"); monkeypatch.setattr(settings, "cloudflare_zone_id", "")
    client, calls = cloudflare(**kw)
    async def run():
        async with client: return await DNSAutomation.apply_cloudflare(d or domain(), client)
    out = asyncio.run(run()); return {r["purpose"]: r for r in out["results"]}, calls, out

def test_cloudflare_creates_the_missing_records(monkeypatch):
    results, calls, out = apply(monkeypatch)
    assert out["zone_id"] == "zone1" and {p: r["action"] for p, r in results.items()} == {"SPF": "created", "DKIM": "created", "DMARC": "created", "MX": "created"}
    posted = {c[3]["name"]: c[3] for c in calls if c[0] == "POST"}
    assert posted["getacme.com"]["type"] in ("TXT", "MX") and len(posted) == 3 and len([c for c in calls if c[0] == "POST"]) == 4
    assert posted["_dmarc.getacme.com"] == {"type": "TXT", "name": "_dmarc.getacme.com", "ttl": 3600, "content": '"v=DMARC1; p=none; rua=mailto:dmarc@getacme.com"'}
    assert [c[3] for c in calls if c[0] == "POST" and c[3]["type"] == "MX"] == [{"type": "MX", "name": "getacme.com", "ttl": 3600, "content": "smtp.google.com", "priority": 1}]

def test_cloudflare_never_overwrites_a_record_that_is_already_there(monkeypatch):
    existing = {("TXT", "getacme.com"): ['"google-site-verification=abc"', '"v=spf1 include:mailgun.org ~all"'],
                ("TXT", "_dmarc.getacme.com"): ['"v=DMARC1; p=none; rua=mailto:dmarc@getacme.com"']}
    results, calls, _ = apply(monkeypatch, existing=existing)
    assert {p: r["action"] for p, r in results.items()} == {"SPF": "conflict", "DKIM": "created", "DMARC": "exists", "MX": "created"}
    assert "include:mailgun.org" in results["SPF"]["detail"] and sorted(c[3]["type"] for c in calls if c[0] == "POST") == ["MX", "TXT"]

def test_cloudflare_skips_records_without_a_value_and_reports_refusals(monkeypatch):
    results, calls, _ = apply(monkeypatch, d=domain(dkim_value=None), fail_create=True)
    assert results["DKIM"]["action"] == "skipped" and results["SPF"]["action"] == "failed" and "Authentication error" in results["SPF"]["detail"]

def test_cloudflare_finds_the_parent_zone_of_a_subdomain_and_needs_a_token(monkeypatch):
    _, calls, out = apply(monkeypatch, d=domain(domain="mail.getacme.com"), zones=["getacme.com"])
    assert out["zone_id"] == "zone1" and [c[2]["name"] for c in calls if c[1].endswith("/zones")] == ["mail.getacme.com", "getacme.com"]
    with pytest.raises(DomainError, match="No Cloudflare zone"): apply(monkeypatch, zones=["other.com"])
    monkeypatch.setattr(settings, "cloudflare_api_token", "")
    with pytest.raises(DomainError, match="CLOUDFLARE_API_TOKEN"): asyncio.run(DNSAutomation.apply_cloudflare(domain()))


def test_a_second_reply_check_does_not_read_the_inboxes_while_one_is_running(monkeypatch):
    # Two overlapping runs counted one soft bounce twice in the Docker run.
    from contextlib import contextmanager
    from app.tasks import check_replies
    from app.services.locks import Busy
    read = []
    async def fake_check(db): read.append(1); return 1
    @contextmanager
    def held(name): raise Busy(name); yield
    monkeypatch.setattr(check_replies.ReplyHandler, "check_replies", fake_check)
    monkeypatch.setattr(check_replies, "exclusive", held)
    assert check_replies.check_replies_task.run() == {"skipped": "already running"} and read == []
