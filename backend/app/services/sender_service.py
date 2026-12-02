import asyncio, functools, html, logging, smtplib, uuid, re
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate
from urllib.parse import quote
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.models.email_log import EmailLog
from app.models.lead import Lead, LeadStatus
from app.services.mailbox_service import MailboxService
from app.services.spam_prevention import SpamPrevention
from app.services.compliance_service import ComplianceService
from app.services.retry_service import sync_retry, RetryConfig
from app.services.observability import track_latency, SMTP_SEND_DURATION, EMAILS_SENT, EMAILS_BOUNCED

logger = logging.getLogger("cold_email_agent")

# Leads in these states are never emailed, whatever asked for the send.
BLOCKED_STATUSES = (LeadStatus.UNSUBSCRIBED, LeadStatus.BOUNCED, LeadStatus.INVALID)

class SuppressedLeadError(Exception):
    """Raised when a send is attempted to a lead who opted out, bounced or has a bad address."""

def message_id_for(tracking_id: str) -> str:
    return f"<{tracking_id}@coldemail.local>"

class SenderService:
    @staticmethod
    def can_email(lead: Lead) -> bool:
        return not lead.do_not_contact and lead.status not in BLOCKED_STATUSES

    @staticmethod
    @track_latency(SMTP_SEND_DURATION)
    async def send_email(lead: Lead, campaign_id: uuid.UUID | None, subject: str, body_html: str, body_text: str, db: AsyncSession):
        # Both checks run before anything touches SMTP and neither marks the lead as bounced.
        if not SenderService.can_email(lead): raise SuppressedLeadError(f"Lead {lead.id} must not be emailed (opted out, bounced or invalid)")
        ComplianceService.require_identity()
        tracking_id = str(uuid.uuid4())
        spam_check = SpamPrevention.calculate_spam_score(subject, body_text)
        if not spam_check["pass"]: logger.warning("Spam warning for lead %s: score=%s", lead.id, spam_check["score"])
        body_html = SenderService._inject_tracking(body_html, tracking_id)
        body_html = ComplianceService.inject_compliance_footer(body_html, str(lead.id))
        unsubscribe_url = ComplianceService.unsubscribe_url(str(lead.id))
        body_text = f"{body_text}\n\n--\n{settings.company_name.strip()}\n{settings.company_address.strip()}\nUnsubscribe: {unsubscribe_url}"
        msg = MIMEMultipart("alternative")
        msg["To"] = lead.email; msg["Subject"] = subject; msg["Message-ID"] = message_id_for(tracking_id); msg["Date"] = formatdate(localtime=False)
        msg["List-Unsubscribe"] = f"<{unsubscribe_url}>"; msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        mailbox = await MailboxService.get_available_mailbox(db)
        if mailbox:
            msg["From"] = mailbox.email; sh, sp = mailbox.smtp_host, mailbox.smtp_port; su, pw = mailbox.smtp_user, mailbox.smtp_password
        else:
            msg["From"] = settings.smtp_user; sh, sp = settings.smtp_host, settings.smtp_port; su, pw = settings.smtp_user, settings.smtp_password
        msg.attach(MIMEText(body_text, "plain")); msg.attach(MIMEText(body_html, "html"))
        loop = asyncio.get_event_loop()
        try:
            await loop.run_in_executor(None, functools.partial(sync_retry,SenderService._smtp_send, msg, sh, sp, su, pw, retry_config=RetryConfig(max_retries=3, base_delay=2.0), circuit_breaker_name="smtp", retryable_exceptions=(smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, ConnectionError, TimeoutError), breaker_ignore=(smtplib.SMTPRecipientsRefused,)))
        except smtplib.SMTPRecipientsRefused:
            # The receiving server rejected this address: a real bounce.
            EMAILS_SENT.labels(status="failed").inc(); EMAILS_BOUNCED.inc()
            db.add(EmailLog(lead_id=lead.id, campaign_id=campaign_id, subject=subject, body_html=body_html, body_text=body_text, bounced=True))
            lead.status = LeadStatus.BOUNCED; await db.commit(); raise
        except Exception:
            # Our side failed (login, network, breaker open). The lead is fine and can be retried.
            EMAILS_SENT.labels(status="failed").inc(); raise
        EMAILS_SENT.labels(status="success").inc()
        log = EmailLog(lead_id=lead.id, campaign_id=campaign_id, subject=subject, body_html=body_html, body_text=body_text, message_id=msg["Message-ID"], sent_at=datetime.now(timezone.utc))
        db.add(log)
        if lead.status != LeadStatus.REPLIED: lead.status = LeadStatus.CONTACTED
        if mailbox: await MailboxService.increment_sent_count(mailbox.id, db)
        await db.commit(); return log

    @staticmethod
    def _smtp_send(msg, host, port, user, password):
        with smtplib.SMTP(host, port, timeout=30) as server: server.starttls(); server.login(user, password); server.send_message(msg)

    @staticmethod
    def _inject_tracking(html_body: str, tracking_id: str) -> str:
        pixel = f"<img src=\"{settings.tracking_domain}/api/track/open/{tracking_id}\" width=\"1\" height=\"1\" style=\"display:none;\" />"
        def replace_link(match):
            target = html.unescape(match.group(1))
            if not target.lower().startswith(("http://", "https://")): return match.group(0)
            # The whole target is percent-encoded so its own query string survives the redirect.
            return f"href=\"{settings.tracking_domain}/api/track/click/{tracking_id}?url={quote(target, safe='')}\""
        return re.sub(r"href=\"([^\"]+)\"", replace_link, html_body) + pixel
