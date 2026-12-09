"""Checks that need no database, no SMTP server and no API key."""
import asyncio, smtplib, uuid
from types import SimpleNamespace as NS
from unittest.mock import MagicMock
from urllib.parse import urlparse, parse_qs
import pytest

from app.config import settings
from app.models.lead import LeadStatus
from app.services.case_study_matcher import CaseStudyMatcher
from app.services.compliance_service import ComplianceService, SenderIdentityError
from app.services.email_generator import EmailGenerator
from app.services.lead_scoring import LeadScoring
from app.services.meeting_service import MeetingService
from app.services.multi_language import MultiLanguageService
from app.services.bounce import classify_report
from app.services.reply_handler import ReplyHandler
from app.services.retry_service import CircuitBreaker, RetryConfig, circuit_breakers, sync_retry
from app.services.sender_service import SenderService, SuppressedLeadError
from app.services.spam_prevention import SpamPrevention
from app.services.verification_service import VerificationService


def lead(**kw):
    base = dict(id=uuid.uuid4(), email="asha@example.com", first_name="Asha", last_name="Rao", title="CEO", company="Acme",
                linkedin_url=None, email_verified=True, enrichment_data={}, do_not_contact=False, status=LeadStatus.VERIFIED)
    base.update(kw); return NS(**base)


# --- who may be emailed

@pytest.mark.parametrize("change", [dict(do_not_contact=True), dict(status=LeadStatus.UNSUBSCRIBED), dict(status=LeadStatus.BOUNCED), dict(status=LeadStatus.INVALID)])
def test_suppressed_lead_is_never_sent_to(change, monkeypatch):
    smtp = MagicMock(); monkeypatch.setattr(SenderService, "_smtp_send", smtp)
    with pytest.raises(SuppressedLeadError):
        asyncio.run(SenderService.send_email(lead=lead(**change), campaign_id=None, subject="Hi", body_html="<p>x</p>", body_text="x", db=None))
    assert smtp.call_count == 0


def test_send_refused_without_sender_identity(monkeypatch):
    smtp = MagicMock(); monkeypatch.setattr(SenderService, "_smtp_send", smtp)
    monkeypatch.setattr(settings, "company_address", "")
    with pytest.raises(SenderIdentityError):
        asyncio.run(SenderService.send_email(lead=lead(), campaign_id=None, subject="Hi", body_html="<p>x</p>", body_text="x", db=None))
    assert smtp.call_count == 0


@pytest.mark.parametrize("domain", ["", "localhost:8000", "http://localhost:8000", "https://localhost", "http://mail.acme-corp.io", "https://api.internal",
    "https://backend", "https://192.168.1.20", "https://127.0.0.1:8000", "https://example.com", "https://mail.example.org", "ftp://mail.acme-corp.io"])
def test_send_refused_without_a_public_https_tracking_domain(domain, monkeypatch):
    smtp = MagicMock(); monkeypatch.setattr(SenderService, "_smtp_send", smtp)
    monkeypatch.setattr(settings, "allow_insecure_tracking_domain", False); monkeypatch.setattr(settings, "tracking_domain", domain)
    assert ComplianceService.send_blocker()
    with pytest.raises(SenderIdentityError):
        asyncio.run(SenderService.send_email(lead=lead(), campaign_id=None, subject="Hi", body_html="<p>x</p>", body_text="x", db=None))
    assert smtp.call_count == 0


@pytest.mark.parametrize("domain", ["https://mail.acme-corp.io", "https://acme-corp.io:8443/", "https://8.8.8.8"])
def test_public_https_tracking_domain_is_accepted(domain, monkeypatch):
    monkeypatch.setattr(settings, "allow_insecure_tracking_domain", False); monkeypatch.setattr(settings, "tracking_domain", domain)
    assert ComplianceService.send_blocker() is None


def test_insecure_tracking_domain_needs_the_local_testing_switch(monkeypatch):
    monkeypatch.setattr(settings, "tracking_domain", "http://localhost:8000")
    assert ComplianceService.send_blocker() is None  # the test settings turn the switch on
    monkeypatch.setattr(settings, "tracking_domain", "localhost:8000")
    assert ComplianceService.send_blocker()  # still has to be a web address


def test_footer_names_sender_and_links_unsubscribe():
    footer = ComplianceService.generate_can_spam_footer("LEAD-ID")
    assert "Test Sender Ltd" in footer and "1 Test Street, Testville" in footer
    assert "http://localhost:8000/api/compliance/unsubscribe/LEAD-ID" in footer
    assert "prior relationship" not in footer


def test_footer_escapes_html_in_sender_name(monkeypatch):
    monkeypatch.setattr(settings, "company_name", "A <b>& B")
    assert "A &lt;b&gt;&amp; B" in ComplianceService.generate_can_spam_footer("x")


# --- tracking links

def test_tracked_link_keeps_its_query_string():
    out = SenderService._inject_tracking('<p><a href="https://example.com/x?a=1&amp;b=2">x</a></p>', "TID")
    href = out.split('href="')[1].split('"')[0]
    assert parse_qs(urlparse(href).query)["url"] == ["https://example.com/x?a=1&b=2"]
    assert "/api/track/open/TID" in out


def test_mailto_links_are_left_alone():
    out = SenderService._inject_tracking('<a href="mailto:a@example.com">m</a>', "TID")
    assert 'href="mailto:a@example.com"' in out


# --- retry and circuit breaker

def boom(): raise ConnectionError("down")

def test_one_failed_call_does_not_open_the_breaker(monkeypatch):
    monkeypatch.setattr("app.services.retry_service.time.sleep", lambda s: None)
    circuit_breakers["t1"] = CircuitBreaker("t1", failure_threshold=3)
    with pytest.raises(ConnectionError):
        sync_retry(boom, retry_config=RetryConfig(max_retries=3), circuit_breaker_name="t1", retryable_exceptions=(ConnectionError,))
    assert circuit_breakers["t1"].state == "closed" and circuit_breakers["t1"].failure_count == 1


def test_repeated_failed_calls_open_the_breaker(monkeypatch):
    monkeypatch.setattr("app.services.retry_service.time.sleep", lambda s: None)
    circuit_breakers["t2"] = CircuitBreaker("t2", failure_threshold=3)
    for _ in range(3):
        with pytest.raises(ConnectionError):
            sync_retry(boom, retry_config=RetryConfig(max_retries=0), circuit_breaker_name="t2", retryable_exceptions=(ConnectionError,))
    assert circuit_breakers["t2"].state == "open"


def test_bad_recipient_does_not_count_against_the_breaker():
    circuit_breakers["t3"] = CircuitBreaker("t3", failure_threshold=1)
    def refused(): raise smtplib.SMTPRecipientsRefused({})
    with pytest.raises(smtplib.SMTPRecipientsRefused):
        sync_retry(refused, circuit_breaker_name="t3", retryable_exceptions=(ConnectionError,), breaker_ignore=(smtplib.SMTPRecipientsRefused,))
    assert circuit_breakers["t3"].state == "closed"


# --- replies

@pytest.mark.parametrize("body", ["Please stop emailing me.", "Unsubscribe", "Not interested, thanks.", "take me off your list"])
def test_opt_out_phrases_are_negative_without_a_model(body):
    assert asyncio.run(ReplyHandler.classify(body)) == "negative"


def test_quoted_original_does_not_trigger_opt_out():
    body = "Sounds good, call me Tuesday.\n\n> If this is not useful, reply 'unsubscribe' and I will stop."
    # Without a model the keyword rules read the person's own words as a yes; the quoted "unsubscribe" is ignored.
    assert asyncio.run(ReplyHandler.classify(body)) == "positive"


def _report(action, status, with_original=True):
    import email
    raw = ("From: MAILER-DAEMON@mail.example.com\nTo: sender@example.com\nSubject: Undelivered Mail Returned to Sender\n"
           'MIME-Version: 1.0\nContent-Type: multipart/report; report-type=delivery-status; boundary="B"\n\n'
           "--B\nContent-Type: text/plain\n\nThis is the mail system.\n\n"
           f"--B\nContent-Type: message/delivery-status\n\nReporting-MTA: dns; mail.example.com\n\nFinal-Recipient: rfc822; nobody@example.com\nAction: {action}\nStatus: {status}\n\n")
    if with_original: raw += "--B\nContent-Type: message/rfc822\n\nMessage-ID: <abc123@coldemail.local>\nSubject: Hi\n\nBody\n\n"
    return email.message_from_string(raw + "--B--\n")

def test_bounce_report_gives_the_original_message_id():
    assert classify_report(_report("failed", "5.1.1")) == ("hard", ["<abc123@coldemail.local>"])

def test_delay_notice_and_normal_mail_are_not_bounces():
    import email
    assert classify_report(_report("delayed", "4.4.1")) == (None, [])
    assert classify_report(email.message_from_string("Subject: Re: Hi\n\nSounds good")) == (None, [])

def test_out_of_office_is_recognised():
    assert asyncio.run(ReplyHandler.classify("I am out of the office until Monday.")) == "out_of_office"


# --- email generation

def generate(text, check='{"unsupported": []}'):
    g = EmailGenerator(); g.client = MagicMock()
    g.client.messages.create.side_effect = [NS(content=[NS(type="thinking", thinking="..."), NS(type="text", text=t)]) for t in (text, check)]
    camp = NS(subject_template="Hi {{ lead.first_name }}", body_template="Hello {{ lead.first_name }}", sender_name="Sam")
    out = asyncio.run(g.generate_personalized_email(lead(), camp))
    return out, [c.kwargs for c in g.client.messages.create.call_args_list]


def test_generator_reads_json_inside_a_code_fence():
    out, calls = generate('```json\n{"subject": "Quick question", "body_text": "Hi Asha. Worth a short call?", "evidence": null}\n```')
    assert (out["subject"], out["body_text"], out["body_html"]) == ("Quick question", "Hi Asha. Worth a short call?", "<p>Hi Asha. Worth a short call?</p>")
    assert out["claim_check"] == {"by": settings.anthropic_check_model, "removed": []} and out["evidence_id"] is None and out["step_type"] == "first"
    # The writer, then the smaller checking model.
    assert [c["model"] for c in calls] == [settings.anthropic_model, settings.anthropic_check_model] and "temperature" not in calls[0]


def test_generator_falls_back_to_template_on_bad_reply():
    out, _ = generate("Sorry, I cannot do that.")
    assert out["subject"] == "Hi Asha" and out["body_text"] == "Hello Asha"


def test_generator_uses_template_when_no_api_key():
    camp = NS(subject_template="Hi {{ lead.first_name }}", body_template="Hello <{{ lead.first_name }}>")
    out = asyncio.run(EmailGenerator().generate_personalized_email(lead(), camp))
    assert out["subject"] == "Hi Asha" and out["body_html"] == "<p>Hello &lt;Asha&gt;</p>"


# --- smaller services

def test_spam_check_matches_whole_words_only():
    assert SpamPrevention.calculate_spam_score("Congrats on the award", "A profitable year for the winners.")["flagged_words"] == []
    assert "guaranteed" in SpamPrevention.calculate_spam_score("Hello", "Results guaranteed.")["flagged_words"]


def test_scoring_and_case_study_accept_missing_enrichment_values():
    l = lead(enrichment_data={"company_size": None, "industry": None})
    assert LeadScoring.score_lead(l, target_industries=["saas"])["total_score"] > 0
    assert CaseStudyMatcher.find_best_match(l) is None


def test_language_detection_ignores_place_names():
    assert MultiLanguageService.detect_language(lead(company="Müller GmbH", title="Leiter", enrichment_data=None)) == "de"
    assert MultiLanguageService.detect_language(lead(company="Paris Hilton Hotels", title="Founder", enrichment_data=None)) == "en"


def test_booking_link_uses_configured_calendar(monkeypatch):
    link = asyncio.run(MeetingService.generate_booking_link(lead()))
    assert link == "https://calendly.com/test-sender/15min?name=Asha+Rao&email=asha%40example.com"
    monkeypatch.setattr(settings, "calendly_url", "")
    assert asyncio.run(MeetingService.generate_booking_link(lead())) == ""


def test_verification_rejects_bad_syntax():
    assert asyncio.run(VerificationService.verify_email("not-an-email"))["valid"] is False
    assert asyncio.run(VerificationService.verify_email("asha@example.com"))["valid"] is True
