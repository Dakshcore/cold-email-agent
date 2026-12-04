"""Tier 3 (reply rate) checks that need no database, no network and no API key."""
import asyncio, random, socket, uuid
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import MagicMock
import httpx, pytest
from pydantic import ValidationError

from app.config import settings
from app.schemas.campaign import CampaignCreate, ABTestCreate
from app.services import research_service
from app.services.ab_testing_service import ABTestingService, msprt_p_value
from app.services.email_generator import EmailGenerator
from app.services.pacing import PacingService
from app.services.reply_handler import ReplyHandler
from app.services.research_service import ResearchService

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)  # a Friday

def lead(**kw):
    base = dict(id=uuid.uuid4(), workspace_id=uuid.uuid4(), email="asha@acme.io", first_name="Asha", last_name="Rao", title="CEO", company="Acme",
                linkedin_url=None, website=None, timezone=None, enrichment_data={})
    base.update(kw); return NS(**base)

def fact(text, url="https://acme.io/blog/x", kind="post"): return NS(id=uuid.uuid4(), text=text, source_url=url, kind=kind)


# --- research

HOME = """<html><head><meta name="description" content="Acme builds payroll software for restaurants.">
<link rel="alternate" type="application/rss+xml" href="/feed.xml"><script src="https://js.hs-scripts.com/1.js"></script></head>
<body><img src="/wp-content/a.png"></body></html>"""
FEED = """<?xml version="1.0"?><rss><channel>
<item><title>We opened a Berlin office</title><link>https://acme.io/blog/berlin</link><pubDate>Tue, 01 Dec 2026 09:00:00 GMT</pubDate></item>
<item><title>Old news</title><link>https://acme.io/blog/old</link><pubDate>Mon, 01 Jan 2024 09:00:00 GMT</pubDate></item>
<item><title>No date</title><link>https://acme.io/blog/nodate</link></item>
</channel></rss>"""

def test_homepage_gives_description_feed_and_tools():
    out = ResearchService.parse_homepage(HOME, "https://acme.io/")
    assert out == {"description": "Acme builds payroll software for restaurants.", "feeds": ["https://acme.io/feed.xml"], "tech": ["HubSpot", "WordPress"]}

def test_feed_keeps_recent_dated_posts_only():
    posts = ResearchService.parse_feed(FEED, "https://acme.io/feed.xml", NOW)
    assert [p["title"] for p in posts] == ["We opened a Berlin office"]

def test_feed_with_entity_declarations_is_refused():
    assert ResearchService.parse_feed('<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "x">]><rss><channel><item><title>&a;</title></item></channel></rss>', "https://acme.io/f", NOW) == []

def test_collect_builds_sourced_facts(monkeypatch):
    monkeypatch.setattr(settings, "research_allow_private_hosts", True)
    def handler(request):
        return httpx.Response(200, text=FEED if request.url.path == "/feed.xml" else HOME)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c: return await ResearchService.collect(lead(), c, NOW)
    found = asyncio.run(run())
    assert [(f["kind"], f["text"], f["source_url"]) for f in found] == [
        ("company", "acme.io describes itself as: Acme builds payroll software for restaurants.", "https://acme.io"),
        ("tech", "The acme.io homepage loads HubSpot, WordPress.", "https://acme.io"),
        ("post", 'Published "We opened a Berlin office" on 01 December 2026.', "https://acme.io/blog/berlin")]

def test_free_mail_leads_have_no_site_to_read():
    assert ResearchService.site_for(lead(email="asha@gmail.com")) is None
    assert ResearchService.site_for(lead(email="asha@gmail.com", website="acme.io")) == "https://acme.io"

@pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://10.0.0.5/", "http://169.254.169.254/latest", "file:///etc/passwd", "ftp://acme.io/"])
def test_private_and_odd_addresses_are_refused(url, monkeypatch):
    monkeypatch.setattr(settings, "research_allow_private_hosts", False)
    assert asyncio.run(ResearchService._allowed(url)) is False

def test_redirect_to_a_private_address_is_not_followed(monkeypatch):
    monkeypatch.setattr(settings, "research_allow_private_hosts", False)
    real = socket.getaddrinfo
    monkeypatch.setattr(research_service.socket, "getaddrinfo", lambda host, *a, **k: [(2, 1, 6, "", ("93.184.215.14", 80))] if host == "acme.io" else real(host, *a, **k))
    seen = []
    def handler(request):
        seen.append(str(request.url)); return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c: return await ResearchService.fetch(c, "https://acme.io/")
    assert asyncio.run(run()) is None and seen == ["https://acme.io/"]


# --- the writer must cite one fact, and the claim check strips what nothing backs

CAMP = NS(subject_template="Quick idea for {{ lead.company }}", body_template="We help teams like yours hire faster.", sender_name="Sam")

def write(reply, check='{"unsupported": []}', evidence=None):
    g = EmailGenerator(); g.client = MagicMock()
    g.client.messages.create.side_effect = [NS(content=[NS(type="text", text=t)]) for t in (reply, check)]
    return asyncio.run(g.generate_personalized_email(lead(), CAMP, evidence=evidence))

def test_cited_fact_is_recorded():
    facts = [fact("Published \"Hiring in Berlin\" on 01 December 2026."), fact("Published \"We opened a Berlin office\" on 01 December 2026.", "https://acme.io/blog/berlin")]
    out = write('{"subject": "Berlin", "body_text": "Saw you opened a Berlin office. Could we help you hire there? Open to a short call?", "evidence": "E2"}', evidence=facts)
    assert out["evidence_id"] == facts[1].id and out["evidence_url"] == "https://acme.io/blog/berlin" and out["claim_check"]["removed"] == []

def test_citing_no_fact_falls_back_to_the_template():
    out = write('{"subject": "Hi", "body_text": "Hello there. A short call?", "evidence": "E9"}', evidence=[fact("Published \"Berlin\" on 01 December 2026.")])
    assert out["claim_check"]["by"] == "template" and out["body_text"] == "We help teams like yours hire faster."

def test_unbacked_sentences_are_removed():
    body = "Saw you opened a Berlin office. You raised a big round last month. We cut hiring time by 40% for clients. Open to a short call?"
    out = write('{"subject": "Berlin", "body_text": "' + body + '", "evidence": "E1"}', check='{"unsupported": ["You raised a big round last month."]}',
                evidence=[fact("Published \"We opened a Berlin office\" on 01 December 2026.")])
    # The model flagged the funding claim; the number rule caught the 40% that no source states.
    assert out["claim_check"]["removed"] == ["We cut hiring time by 40% for clients.", "You raised a big round last month."]
    assert out["body_text"] == "Saw you opened a Berlin office. Open to a short call?"

def test_check_that_removes_the_cited_fact_falls_back():
    out = write('{"subject": "Berlin", "body_text": "Saw you opened a Berlin office. Open to a short call?", "evidence": "E1"}',
                check='{"unsupported": ["Saw you opened a Berlin office."]}', evidence=[fact("Published \"We opened a Berlin office\" on 01 December 2026.")])
    assert out["claim_check"]["by"] == "template"

def test_unusable_check_answer_falls_back():
    out = write('{"subject": "Hi", "body_text": "Hello Asha. Open to a short call?", "evidence": null}', check="I cannot help with that.")
    assert out["claim_check"]["by"] == "template"

def test_numbers_in_the_ask_are_not_claims():
    assert EmailGenerator.unsourced_numbers("Open to a 15 minute call? We saved 3 hours a week.", "") == ["We saved 3 hours a week."]

def test_template_records_the_fact_it_prints():
    camp = NS(subject_template="Hi", body_template="{% if evidence %}{{ evidence.text }}{% endif %} Open to a call?", sender_name="Sam")
    f = fact("Published \"Berlin\" on 01 December 2026.")
    out = asyncio.run(EmailGenerator().generate_personalized_email(lead(), camp, evidence=[f]))
    assert out["evidence_id"] == f.id and out["body_text"].startswith("Published") and out["step_type"] == "first"
    plain = asyncio.run(EmailGenerator().generate_personalized_email(lead(), CAMP, evidence=[f]))
    assert plain["evidence_id"] is None

def test_follow_up_uses_its_own_text_and_type():
    out = asyncio.run(EmailGenerator().generate_personalized_email(lead(), CAMP, step={"type": "breakup", "body_template": "Last note from me, {{ lead.first_name }}."}))
    assert out["body_text"] == "Last note from me, Asha." and out["step_type"] == "breakup"

def test_a_template_written_in_html_keeps_its_links_and_escapes_lead_data():
    step = {"type": "value", "body_template": 'Hi {{ lead.first_name }}. <a href="https://example.com/x?a=1&b=2">Details</a>'}
    out = asyncio.run(EmailGenerator().generate_personalized_email(lead(first_name="<b>Asha</b>"), CAMP, step=step))
    assert '<a href="https://example.com/x?a=1&b=2">Details</a>' in out["body_html"] and "&lt;b&gt;Asha&lt;/b&gt;" in out["body_html"]
    assert out["body_text"] == "Hi <b>Asha</b>. Details (https://example.com/x?a=1&b=2)"

def test_a_plain_text_template_is_escaped():
    out = asyncio.run(EmailGenerator().generate_personalized_email(lead(), CAMP, step={"type": "value", "body_template": "Is 2 < 3, {{ lead.first_name }}?"}))
    assert out["body_html"] == "<p>Is 2 &lt; 3, Asha?</p>" and out["body_text"] == "Is 2 < 3, Asha?"


# --- send windows and the company limit

CAMPAIGN = NS(send_window="9-17", timezone="UTC")

def test_inside_the_window_sends_now():
    assert PacingService.next_window(lead(timezone="Europe/London"), CAMPAIGN, NOW) is None

def test_before_hours_waits_for_the_lead_morning():
    # 12:00 UTC on Friday is 07:00 in New York: wait for 09:00 there, 14:00 UTC.
    assert PacingService.next_window(lead(timezone="America/New_York"), CAMPAIGN, NOW) == datetime(2026, 12, 4, 14, 0, tzinfo=timezone.utc)

def test_friday_evening_waits_for_monday():
    # 12:00 UTC on Friday is 21:00 in Tokyo: the next window is Monday 09:00 there.
    assert PacingService.next_window(lead(timezone="Asia/Tokyo"), CAMPAIGN, NOW) == datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)

def test_unknown_lead_zone_uses_the_campaign_zone():
    assert PacingService.next_window(lead(timezone="Mars/Base"), NS(send_window="9-17", timezone="America/New_York"), NOW) == datetime(2026, 12, 4, 14, 0, tzinfo=timezone.utc)

def test_company_key_groups_by_domain_but_not_free_mail():
    assert PacingService.company_key(lead(email="Asha@Acme.io")) == ("domain", "acme.io")
    assert PacingService.company_key(lead(email="asha@gmail.com")) == ("email", "asha@gmail.com")


# --- replies

@pytest.mark.parametrize("body,expected", [
    ("I am out of the office, back on 14 December.", datetime(2026, 12, 15, tzinfo=timezone.utc)),
    ("Away until January 5th with limited access.", datetime(2027, 1, 6, tzinfo=timezone.utc)),
    ("On leave. I return 2026-12-21.", datetime(2026, 12, 22, tzinfo=timezone.utc)),
    ("Out of office, limited access to email.", datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)),
])
def test_out_of_office_return_date(body, expected):
    assert ReplyHandler.return_date(body, NOW) == expected

@pytest.mark.parametrize("body,expected", [
    ("I'm not the right person for this, you should talk to Priya.", "wrong_person"),
    ("Asha has left the company.", "wrong_person"),
    ("Happy to chat, send me a link.", "positive"),
    ("Thanks.", "neutral"),
])
def test_keyword_rules_without_a_model(body, expected):
    assert asyncio.run(ReplyHandler.classify(body)) == expected


# --- A/B tests

def simulate(rate_a, rate_b, seed, max_n=2000, every=25):
    """Run one test, checking every `every` sends per arm, the way the hourly task would. Returns the winner or None."""
    rng = random.Random(seed); ra = rb = 0; p = None
    for n in range(1, max_n + 1):
        ra += rng.random() < rate_a; rb += rng.random() < rate_b
        if n % every: continue
        p, winner = ABTestingService.decide({"A": {"sent": n, "replies": ra}, "B": {"sent": n, "replies": rb}}, p)
        if winner: return winner
    return None

def test_no_difference_rarely_declares_a_winner():
    runs = 300
    false_winners = sum(simulate(0.05, 0.05, seed) is not None for seed in range(runs))
    assert false_winners / runs <= settings.ab_alpha

def test_a_real_difference_is_found():
    assert sum(simulate(0.03, 0.10, seed) == "B" for seed in range(50)) >= 45

def test_no_winner_before_the_minimum_sample():
    p, winner = ABTestingService.decide({"A": {"sent": 99, "replies": 1}, "B": {"sent": 99, "replies": 60}}, None)
    assert p <= settings.ab_alpha and winner is None

def test_p_value_never_goes_up():
    low = msprt_p_value(5, 200, 30, 200, 0.02)
    assert msprt_p_value(10, 400, 11, 400, 0.02, low) == low

def test_assignment_is_stable_and_roughly_even():
    test = NS(id=uuid.uuid4(), traffic_split={"A": 0.5, "B": 0.5})
    leads = [NS(id=uuid.uuid4()) for _ in range(2000)]
    first = [ABTestingService.assign_variant(test, l) for l in leads]
    assert first == [ABTestingService.assign_variant(test, l) for l in leads] and 900 <= first.count("A") <= 1100


# --- campaign settings

BASE = dict(name="c", subject_template="s", body_template="b", sender_name="Sam", sender_email="sam@acme.io")

def test_typed_steps_are_accepted():
    c = CampaignCreate(**BASE, sequence_steps=[{"type": "value", "delay_days": 3}, {"type": "Breakup", "delay_days": 5}], send_window="8 - 18", timezone="Europe/London")
    assert [s.type for s in c.sequence_steps] == ["value", "breakup"] and c.send_window == "8-18"

@pytest.mark.parametrize("change", [
    dict(sequence_steps=[{"type": "pitch"}]),
    dict(sequence_steps=[{"type": "breakup"}, {"type": "value"}]),
    dict(sequence_steps=[{"type": "value", "delay_days": 0}]),
    dict(send_window="17-9"),
    dict(timezone="Mars/Base"),
])
def test_bad_campaign_settings_are_refused(change):
    with pytest.raises(ValidationError): CampaignCreate(**{**BASE, **change})

def test_ab_variants_must_differ():
    with pytest.raises(ValidationError): ABTestCreate(b={"subject": ""})
    with pytest.raises(ValidationError): ABTestCreate(a={"subject": "Same"}, b={"subject": "Same"})
    assert ABTestCreate(b={"subject": "New"}).b.subject == "New"
