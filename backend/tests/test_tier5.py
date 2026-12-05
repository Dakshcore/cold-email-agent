"""Review before sending and honest open and click counts. No database, SMTP server or API key needed."""
import asyncio, importlib.util, pathlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
import pytest

from app.config import settings
from app.schemas.campaign import CampaignCreate, CampaignUpdate
from app.services import review_policy
from app.services.review_policy import HeldForReview, judge
from app.services.sequence_service import reviewed_content
from app.services.tracking_service import click_reason, ua_reason

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
SAFARI = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"


# --- mailbox trust
def test_a_new_mailbox_is_not_trusted():
    v = judge(0, 0, min_sends=100, max_rate=0.02)
    assert not v["trusted"] and "0 of 100" in v["reason"]

def test_a_mailbox_one_short_of_the_minimum_is_not_trusted():
    assert not judge(99, 0, min_sends=100, max_rate=0.02)["trusted"]

def test_a_mailbox_with_enough_clean_sends_is_trusted():
    v = judge(100, 1, min_sends=100, max_rate=0.02)
    assert v["trusted"] and v["bounce_rate"] == 0.01 and v["reason"] == ""

def test_a_bounce_rate_at_the_limit_is_not_below_it():
    v = judge(100, 2, min_sends=100, max_rate=0.02)
    assert not v["trusted"] and "not below" in v["reason"]

def test_the_defaults_are_100_sends_and_2_percent():
    assert settings.auto_send_min_sends == 100 and settings.auto_send_max_bounce_rate == 0.02

def test_review_always_holds_and_none_sends():
    with pytest.raises(HeldForReview) as e: asyncio.run(review_policy.check("a@x.io", review_policy.ALWAYS, db=None))
    assert e.value.sender == "a@x.io"
    assert asyncio.run(review_policy.check("a@x.io", None, db=None)) is None

def test_auto_send_follows_the_mailbox_record(monkeypatch):
    async def record(sender, db, verdict): return verdict
    monkeypatch.setattr(review_policy, "sender_record", lambda s, db: record(s, db, judge(5, 0, 100, 0.02)))
    with pytest.raises(HeldForReview, match="not trusted yet"): asyncio.run(review_policy.check("a@x.io", review_policy.UNLESS_TRUSTED, db=None))
    monkeypatch.setattr(review_policy, "sender_record", lambda s, db: record(s, db, judge(200, 1, 100, 0.02)))
    assert asyncio.run(review_policy.check("a@x.io", review_policy.UNLESS_TRUSTED, db=None)) is None

def test_campaigns_need_review_unless_told_otherwise():
    c = CampaignCreate(name="n", subject_template="s", body_template="b", sender_name="A", sender_email="a@x.io")
    assert c.auto_send is False and CampaignUpdate().auto_send is None

def test_an_approved_email_is_sent_as_the_reviewer_left_it():
    r = NS(subject="Hi", body_html="<p>Old</p>", body_text="Old", edited_subject="Hello", edited_body="<p>New <b>text</b></p>",
           meta={"evidence_url": "https://e.x/1", "variant": "B", "test_id": "t"})
    c = reviewed_content(r)
    assert (c["subject"], c["body_html"], c["body_text"]) == ("Hello", "<p>New <b>text</b></p>", "New text")
    assert c["evidence_url"] == "https://e.x/1" and c["variant"] == "B"
    r2 = NS(subject="Hi", body_html="<p>Old</p>", body_text="Old", edited_subject=None, edited_body=None, meta=None)
    assert (reviewed_content(r2)["subject"], reviewed_content(r2)["body_text"]) == ("Hi", "Old")


# --- machine opens and clicks
@pytest.mark.parametrize("ua,reason", [
    ("Mozilla/5.0", "apple_mail"), (" Mozilla/5.0 ", "apple_mail"), (SAFARI, None),
    ("Mozilla/5.0 (Windows NT 5.1; rv:11.0) Gecko Firefox/11.0 (via ggpht.com GoogleImageProxy)", None),
    ("curl/8.4.0", "script"), ("python-requests/2.31", "script"), ("python-httpx/0.27.0", "script"), ("", "script"), (None, "script")])
def test_opens_by_apple_mail_and_scripts_are_not_counted_as_people(ua, reason):
    assert ua_reason(ua) == reason

def test_a_click_right_after_the_send_is_a_scanner(monkeypatch):
    monkeypatch.setattr(settings, "bot_click_seconds", 60)
    assert click_reason(SAFARI, T0, T0 + timedelta(seconds=5)) == "too_soon"
    assert click_reason(SAFARI, T0, T0 + timedelta(seconds=61)) is None
    assert click_reason("curl/8", T0, T0 + timedelta(hours=2)) == "script"

def test_an_apple_mail_click_is_a_person():
    # Apple's privacy protection loads images, not links. A click is someone tapping.
    assert click_reason("Mozilla/5.0", T0, T0 + timedelta(hours=1)) is None


# --- migration
def test_migration_0005_follows_0004():
    path = pathlib.Path(__file__).parents[1] / "alembic" / "versions" / "0005_review_and_analytics.py"
    spec = importlib.util.spec_from_file_location("m0005", path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    assert (m.revision, m.down_revision) == ("0005", "0004") and callable(m.downgrade)
