"""Suppression list, per-country rules and the audit record. No database, SMTP server or API key needed."""
import asyncio, uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import MagicMock
import pytest
from sqlalchemy.dialects import postgresql

from app.config import settings
from app.models.lead import Lead, LeadStatus
from app.services import jurisdiction
from app.services.audit import AuditService, GENESIS, event_hash, sends_after_opt_out
from app.services.compliance_service import ComplianceService
from app.services.lead_service import parse_country, parse_when
from app.services.sender_service import RefusedByLaw, SenderService, SuppressedLeadError
from app.services.suppression import SuppressionService, candidates, normalise

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)

def lead(**kw):
    base = dict(id=uuid.uuid4(), workspace_id=uuid.uuid4(), email="asha@acme.io", first_name="Asha", last_name="Rao", title="CEO", company="Acme",
                linkedin_url=None, email_verified=True, enrichment_data={}, do_not_contact=False, status=LeadStatus.VERIFIED, timezone=None,
                country=None, country_from=None, subscriber_type=None, address_source=None, consent_at=None, consent_source=None,
                legal_basis=None, send_block=None)
    base.update(kw); return NS(**base)


# --- suppression entries
@pytest.mark.parametrize("entry,expected", [
    ("Someone@Acme.io", ("someone@acme.io", "email")), ("acme.io", ("acme.io", "domain")), ("@acme.io", ("acme.io", "domain")),
    ("*.acme.io", ("acme.io", "domain")), (" mail.acme.co.uk. ", ("mail.acme.co.uk", "domain"))])
def test_entries_are_normalised(entry, expected):
    assert normalise(entry) == expected

@pytest.mark.parametrize("entry", ["", "acme", "not an address", "a@b", "a@@acme.io", "-acme.io"])
def test_bad_entries_are_refused(entry):
    with pytest.raises(ValueError): normalise(entry)

def test_an_address_is_blocked_by_itself_its_domain_and_parent_domains():
    assert candidates("Asha@Mail.Acme.co.uk") == ["asha@mail.acme.co.uk", "mail.acme.co.uk", "acme.co.uk", "co.uk"]

def test_the_enqueue_filter_matches_addresses_and_domains_in_sql():
    sql = str(SuppressionService.not_suppressed(Lead).compile(dialect=postgresql.dialect()))
    assert "NOT (EXISTS" in sql and "suppressions.applies_to_all" in sql and "LIKE" in sql
    # Correlated to the lead row being picked, not a separate scan of leads.
    assert "FROM suppressions" in sql and "FROM leads" not in sql


# --- which country, and what its rules allow
def test_country_comes_from_import_then_address_then_timezone_then_default(monkeypatch):
    monkeypatch.setattr(settings, "default_country", "")
    assert jurisdiction.country_for(lead(country="DE", country_from="import", email="a@acme.fr")) == ("DE", "import")
    assert jurisdiction.country_for(lead(email="a@acme.fr")) == ("FR", "email domain")
    assert jurisdiction.country_for(lead(email="a@acme.co.uk")) == ("GB", "email domain")
    # .io and friends say nothing about where someone is.
    assert jurisdiction.country_for(lead(email="a@acme.io", timezone="Europe/Berlin")) == ("DE", "timezone")
    assert jurisdiction.country_for(lead(email="a@acme.io")) == (None, None)
    monkeypatch.setattr(settings, "default_country", "us")
    assert jurisdiction.country_for(lead(email="a@acme.com")) == ("US", "default")

def test_unknown_country_is_refused(monkeypatch):
    monkeypatch.setattr(settings, "default_country", "")
    v = jurisdiction.decide(lead(email="a@acme.com"))
    assert not v.allowed and "Country unknown" in v.reason

@pytest.mark.parametrize("country,change,allowed,basis", [
    ("US", {}, True, "opt_out"),
    ("GB", {}, False, None), ("GB", {"subscriber_type": "corporate"}, True, "corporate"), ("GB", {"subscriber_type": "individual"}, False, None),
    ("CA", {}, False, None), ("CA", {"address_source": "https://acme.ca/team"}, True, "published"),
    ("CA", {"address_source": "https://acme.ca/team", "title": None}, False, None),
    ("AU", {"address_source": "https://acme.com.au/about"}, True, "published"),
    ("FR", {}, True, "role"), ("FR", {"title": None}, False, None),
    ("DE", {"subscriber_type": "corporate", "address_source": "https://acme.de"}, False, None),
    ("AT", {}, False, None), ("NL", {}, False, None),
    ("DE", {"consent_at": T0, "consent_source": "webinar sign-up form"}, True, "consent"),
    ("DE", {"consent_at": T0}, False, None),
])
def test_each_rule_set(country, change, allowed, basis):
    v = jurisdiction.decide(lead(country=country, country_from="import", **change))
    assert (v.allowed, v.basis) == (allowed, basis)
    if not allowed: assert v.reason

def test_a_country_without_rules_is_refused_unless_configured(monkeypatch):
    assert not jurisdiction.decide(lead(country="BR", country_from="import")).allowed
    monkeypatch.setattr(settings, "unlisted_country_rule", "opt_out")
    assert jurisdiction.decide(lead(country="BR", country_from="import")).basis == "opt_out"

def test_the_verdict_is_saved_on_the_lead_and_an_imported_country_is_kept():
    l = lead(country="GB", country_from="import"); jurisdiction.apply(l)
    assert (l.country, l.legal_basis) == ("GB", None) and l.send_block.startswith("PECR")
    l.subscriber_type = "corporate"; jurisdiction.apply(l)
    assert (l.legal_basis, l.send_block) == ("corporate", None)
    worked_out = lead(email="a@acme.fr"); jurisdiction.apply(worked_out)
    assert (worked_out.country, worked_out.country_from, worked_out.legal_basis) == ("FR", "email domain", "role")

def test_footer_says_why_in_each_countrys_wording():
    us = lead(country="US", country_from="import", company="A&B")
    lines = jurisdiction.footer_lines(us, jurisdiction.decide(us), "Sender <Ltd>")
    assert lines == ["This email is a business solicitation from Sender &lt;Ltd&gt;."]
    ca = lead(country="CA", country_from="import", address_source="https://acme.ca/team?a=1&b=2")
    assert "published at https://acme.ca/team?a=1&amp;b=2" in jurisdiction.footer_lines(ca, jurisdiction.decide(ca), "S")[0]
    de = lead(country="DE", country_from="import", consent_at=T0, consent_source="form")
    assert jurisdiction.footer_lines(de, jurisdiction.decide(de), "S") == ["You are getting this because you agreed on 01 December 2026 to hear from S."]
    footer = ComplianceService.generate_can_spam_footer("ID", ["Line one."])
    assert "Line one.<br>This is a one-to-one business email" in footer

def test_import_cells_are_read_strictly():
    assert [parse_country(v) for v in ("gb", "UK", " us ", "GBR", "1A", None)] == ["GB", "GB", "US", None, None, None]
    assert parse_when("2026-03-01") == datetime(2026, 3, 1, tzinfo=timezone.utc)
    assert parse_when("2026-03-01T10:00:00Z") == datetime(2026, 3, 1, 10, tzinfo=timezone.utc)
    assert parse_when("last spring") is None


# --- the send path refuses before SMTP
@pytest.fixture
def smtp(monkeypatch):
    sent = MagicMock(); monkeypatch.setattr(SenderService, "_smtp_send", sent)
    async def clean(*a, **k): return False
    monkeypatch.setattr(SenderService, "_suppressed_anywhere", clean)
    return sent

def test_a_suppressed_domain_stops_the_send(smtp, monkeypatch):
    async def blocked(address, ws, db): return NS(kind="domain", value="acme.io", reason="manual")
    monkeypatch.setattr(SuppressionService, "blocked", blocked)
    with pytest.raises(SuppressedLeadError, match="acme.io"):
        asyncio.run(SenderService.send_email(lead=lead(), campaign_id=None, subject="Hi", body_html="<p>x</p>", body_text="x", db=None))
    assert smtp.call_count == 0

def test_a_send_the_rules_refuse_is_recorded_and_not_sent(smtp, monkeypatch):
    async def none(*a, **k): return None
    monkeypatch.setattr(SuppressionService, "blocked", none)
    recorded = []
    async def record(db, ws, kind, **kw): recorded.append((kind, kw.get("country"), kw.get("reason")))
    monkeypatch.setattr(AuditService, "record", record)
    db = MagicMock()
    async def commit(): db.committed = True
    db.commit = commit
    target = lead(country="DE", country_from="import")
    with pytest.raises(RefusedByLaw):
        asyncio.run(SenderService.send_email(lead=target, campaign_id=None, subject="Hi", body_html="<p>x</p>", body_text="x", db=db))
    assert smtp.call_count == 0 and db.committed
    assert recorded[0][:2] == ("send_refused", "DE") and "consent" in recorded[0][2]
    assert target.send_block and target.legal_basis is None
    # It is still a SuppressedLeadError, so callers that stop on those keep working.
    assert issubclass(RefusedByLaw, SuppressedLeadError)


# --- the audit record
def chain(n=4, ws=None):
    ws = ws or uuid.uuid4(); prev = GENESIS; out = []
    kinds = ["lead_imported", "email_sent", "opted_out", "email_sent"]
    for i in range(n):
        at = T0 + timedelta(minutes=i); detail = {"n": i}; email = "asha@acme.io"; kind = kinds[i % 4]
        h = event_hash(ws, None, email, kind, detail, at, prev)
        out.append(NS(id=i + 1, workspace_id=ws, lead_id=None, email=email, kind=kind, detail=detail, created_at=at, prev_hash=prev, hash=h)); prev = h
    return out

def test_an_untouched_chain_verifies():
    assert AuditService.verify_chain(chain()) == {"ok": True, "events": 4, "first_bad_id": None, "problem": None}
    assert AuditService.verify_chain([])["ok"]

def test_an_edited_row_breaks_the_chain():
    events = chain(); events[1].detail = {"n": 99}
    check = AuditService.verify_chain(events)
    assert (check["ok"], check["first_bad_id"], check["problem"]) == (False, 2, "this row was changed")

def test_a_removed_row_breaks_the_chain():
    events = chain(); del events[1]
    check = AuditService.verify_chain(events)
    assert (check["ok"], check["first_bad_id"], check["problem"]) == (False, 3, "the row before it was changed or removed")

def test_hash_does_not_depend_on_the_time_zone_a_time_is_read_in():
    ws = uuid.uuid4(); later = T0.astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert event_hash(ws, None, "a@b.io", "k", {}, T0, GENESIS) == event_hash(ws, None, "a@b.io", "k", {}, later, GENESIS)

def test_a_send_after_an_opt_out_is_flagged():
    found = sends_after_opt_out(chain())
    assert found == [{"event_id": 4, "email": "asha@acme.io", "opted_out_event_id": 3}]
    assert sends_after_opt_out(chain(2)) == []

def test_a_detail_field_called_kind_does_not_clash_with_the_event_kind():
    # Research recorded each fact's kind this way and got "multiple values for argument 'kind'" in the Docker run.
    db = MagicMock(); added = []
    async def execute(*a, **k): return MagicMock(scalar_one_or_none=lambda: None)
    async def flush(): pass
    db.execute, db.flush, db.add = execute, flush, added.append
    event = asyncio.run(AuditService.record(db, uuid.uuid4(), "evidence_found", lead=lead(), kind="post", text="x"))
    assert (event.kind, event.detail, event.email, event.prev_hash) == ("evidence_found", {"kind": "post", "text": "x"}, "asha@acme.io", GENESIS)
    assert AuditService.verify_chain(added)["ok"]

def test_exports():
    events = chain(); check = AuditService.verify_chain(events)
    csv_text = AuditService.to_csv(events)
    assert csv_text.splitlines()[0] == "id,created_at,kind,email,lead_id,detail,prev_hash,hash" and len(csv_text.splitlines()) == 5
    events[0].detail = {"note": "Zoë said “stop” ✓"}
    pdf = AuditService.to_pdf(events, "Record", check)
    assert pdf.startswith(b"%PDF") and len(pdf) > 1000
