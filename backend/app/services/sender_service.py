import asyncio, functools, smtplib, uuid, re
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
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

class SenderService:
    @staticmethod
    @track_latency(SMTP_SEND_DURATION)
    async def send_email(lead: Lead, campaign_id: uuid.UUID | None, subject: str, body_html: str, body_text: str, db: AsyncSession):
        tracking_id = str(uuid.uuid4())
        spam_check = SpamPrevention.calculate_spam_score(subject, body_text)
        if not spam_check["pass"]: print(f"Spam warning for {lead.email}: score={spam_check['score']}")
        body_html = SenderService._inject_tracking(body_html, tracking_id)
        body_html = ComplianceService.inject_compliance_footer(body_html, str(lead.id))
        msg = MIMEMultipart("alternative")
        msg["To"] = lead.email; msg["Subject"] = subject; msg["Message-ID"] = f"<{tracking_id}@coldemail.local>"
        mailbox = await MailboxService.get_available_mailbox(db)
        if mailbox:
            msg["From"] = mailbox.email; sh, sp = mailbox.smtp_host, mailbox.smtp_port; su, pw = mailbox.smtp_user, mailbox.smtp_password
        else:
            msg["From"] = settings.smtp_user; sh, sp = settings.smtp_host, settings.smtp_port; su, pw = settings.smtp_user, settings.smtp_password
        msg.attach(MIMEText(body_text, "plain")); msg.attach(MIMEText(body_html, "html"))
        loop = asyncio.get_event_loop()
        try:
            await loop.run_in_executor(None, functools.partial(sync_retry,SenderService._smtp_send, msg, sh, sp, su, pw, retry_config=RetryConfig(max_retries=3, base_delay=2.0), circuit_breaker_name="smtp", retryable_exceptions=(smtplib.SMTPException, ConnectionError, TimeoutError)))
            EMAILS_SENT.labels(status="success").inc()
            log = EmailLog(lead_id=lead.id, campaign_id=campaign_id, subject=subject, body_html=body_html, body_text=body_text, message_id=msg["Message-ID"], sent_at=datetime.now(timezone.utc))
            db.add(log)
            if lead.status != LeadStatus.REPLIED: lead.status = LeadStatus.CONTACTED
            if mailbox: await MailboxService.increment_sent_count(mailbox.id, db)
            await db.commit(); return log
        except Exception as e:
            EMAILS_SENT.labels(status="failed").inc(); EMAILS_BOUNCED.inc()
            log = EmailLog(lead_id=lead.id, campaign_id=campaign_id, subject=subject, body_html=body_html, body_text=body_text, bounced=True)
            db.add(log); lead.status = LeadStatus.BOUNCED; await db.commit(); raise e

    @staticmethod
    def _smtp_send(msg, host, port, user, password):
        with smtplib.SMTP(host, port) as server: server.starttls(); server.login(user, password); server.send_message(msg)

    @staticmethod
    def _inject_tracking(html: str, tracking_id: str) -> str:
        pixel = f"<img src=\"{settings.tracking_domain}/api/track/open/{tracking_id}\" width=\"1\" height=\"1\" style=\"display:none;\" />"
        def replace_link(match): return f"href=\"{settings.tracking_domain}/api/track/click/{tracking_id}?url={match.group(1)}\""
        return re.sub(r"href=\"([^\"]+)\"", replace_link, html) + pixel
