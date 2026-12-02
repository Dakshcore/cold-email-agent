import asyncio, functools, html, logging, smtplib, uuid, re
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate
from urllib.parse import quote
from datetime import datetime, timezone
from sqlalchemy import select, func, text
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

class DailyCapReached(Exception):
    """Raised when the sending address has used up today's allowance. Nothing was sent; try again tomorrow."""

class SentNotRecorded(Exception):
    """The mail server accepted the email but saving the record failed. The email must not be sent again."""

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
        # Every workspace sends as the same company, so an opt-out or a bounce recorded in one
        # workspace holds in all of them.
        if await SenderService._suppressed_anywhere(lead.email, db): raise SuppressedLeadError(f"{lead.email} opted out or bounced in another workspace")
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
        mailbox = await MailboxService.get_available_mailbox(lead.workspace_id, db)
        if mailbox:
            sender = mailbox.email; sh, sp = mailbox.smtp_host, mailbox.smtp_port; su, pw = mailbox.smtp_user, mailbox.smtp_password
        elif await MailboxService.has_mailboxes(lead.workspace_id, db):
            # Full mailboxes must not spill over into the default account: that would hide the cap.
            raise DailyCapReached("Every mailbox of this workspace has reached its daily limit")
        else:
            sender = settings.smtp_user; sh, sp = settings.smtp_host, settings.smtp_port; su, pw = settings.smtp_user, settings.smtp_password
        msg["From"] = sender
        await SenderService._hold_daily_slot(sender, mailbox, db)
        msg.attach(MIMEText(body_text, "plain")); msg.attach(MIMEText(body_html, "html"))
        loop = asyncio.get_event_loop()
        try:
            await loop.run_in_executor(None, functools.partial(sync_retry,SenderService._smtp_send, msg, sh, sp, su, pw, retry_config=RetryConfig(max_retries=3, base_delay=2.0), circuit_breaker_name="smtp", retryable_exceptions=(smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, ConnectionError, TimeoutError), breaker_ignore=(smtplib.SMTPRecipientsRefused,)))
        except smtplib.SMTPRecipientsRefused:
            # The receiving server rejected this address: a real bounce.
            EMAILS_SENT.labels(status="failed").inc(); EMAILS_BOUNCED.inc()
            db.add(EmailLog(workspace_id=lead.workspace_id, lead_id=lead.id, campaign_id=campaign_id, subject=subject, body_html=body_html, body_text=body_text, bounced=True))
            lead.status = LeadStatus.BOUNCED; await db.commit(); raise
        except Exception:
            # Our side failed (login, network, breaker open). The lead is fine and can be retried.
            EMAILS_SENT.labels(status="failed").inc(); raise
        EMAILS_SENT.labels(status="success").inc()
        try:
            log = EmailLog(workspace_id=lead.workspace_id, lead_id=lead.id, campaign_id=campaign_id, subject=subject, body_html=body_html, body_text=body_text,
                sent_from=sender, message_id=msg["Message-ID"], sent_at=datetime.now(timezone.utc))
            db.add(log)
            if lead.status != LeadStatus.REPLIED: lead.status = LeadStatus.CONTACTED
            if mailbox: mailbox.sent_today += 1
            await db.commit(); return log
        except Exception as e:
            raise SentNotRecorded(f"Email to lead {lead.id} was sent but could not be recorded: {type(e).__name__}") from e

    @staticmethod
    async def _suppressed_anywhere(address: str, db: AsyncSession) -> bool:
        blocked = (Lead.do_not_contact == True) | Lead.status.in_([LeadStatus.UNSUBSCRIBED, LeadStatus.BOUNCED])
        return bool((await db.execute(select(func.count(Lead.id)).where(func.lower(Lead.email) == address.strip().lower(), blocked))).scalar())

    @staticmethod
    async def _hold_daily_slot(sender: str, mailbox, db: AsyncSession):
        """Refuse the send when this address has used today's allowance.
        The lock lets one send at a time through per address and lasts until that send is committed,
        so two campaigns running together cannot both take the last slot of the day."""
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:address))"), {"address": sender})
        if mailbox:
            await db.refresh(mailbox)
            if mailbox.sent_today >= mailbox.daily_limit: raise DailyCapReached(f"{sender} has reached its daily limit of {mailbox.daily_limit}")
            return
        # The default SMTP account has no mailbox row, so its count comes from today's send log (UTC day).
        day_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        sent = (await db.execute(select(func.count(EmailLog.id)).where(EmailLog.sent_from == sender, EmailLog.sent_at >= day_start))).scalar() or 0
        if sent >= settings.max_emails_per_mailbox_per_day:
            raise DailyCapReached(f"{sender} has reached its daily limit of {settings.max_emails_per_mailbox_per_day} (MAX_EMAILS_PER_MAILBOX_PER_DAY)")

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
