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
from app.services.bounce import SOFT, classify_smtp, apply_bounce
from app.services.pacing import PacingService
from app.services import jurisdiction, review_policy
from app.services.audit import AuditService
from app.services.suppression import SuppressionService
from app.services.retry_service import sync_retry, RetryConfig
from app.services.observability import track_latency, SMTP_SEND_DURATION, EMAILS_SENT, EMAILS_BOUNCED

logger = logging.getLogger("cold_email_agent")

# Leads in these states are never emailed, whatever asked for the send.
BLOCKED_STATUSES = (LeadStatus.UNSUBSCRIBED, LeadStatus.BOUNCED, LeadStatus.INVALID)

class SuppressedLeadError(Exception):
    """Raised when a send is attempted to a lead who opted out, bounced or has a bad address."""

class RefusedByLaw(SuppressedLeadError):
    """The rules of the lead's country do not allow this email yet (no consent, unknown country, not a
    corporate subscriber...). The verdict is saved on the lead; fixing the lead's details lets it be sent later."""

class DailyCapReached(Exception):
    """Raised when the sending address has used up today's allowance. Nothing was sent; try again tomorrow."""

class SoftBounce(Exception):
    """The receiving server refused the email for now (mailbox full, try later, policy block).
    Nothing was delivered and the lead may be tried again."""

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
    async def send_email(lead: Lead, campaign_id: uuid.UUID | None, subject: str, body_html: str, body_text: str, db: AsyncSession,
                         paced: bool = False, in_reply_to: str | None = None, prefer_sender: str | None = None, log_fields: dict | None = None,
                         first_contact: bool = True, review: str | None = None):
        """paced: an automatic campaign email, held to the per-company weekly limit (raises NotNow).
        in_reply_to: the Message-ID this email answers, so it lands in the same thread.
        prefer_sender: send from this mailbox when it has room, so a thread keeps one sender.
        log_fields: extra EmailLog columns (evidence, claim check, step type).
        first_contact: False for an answer to a lead who wrote to us. Their country's rules for unsolicited
        email do not apply to it; the suppression list still does.
        review: None sends now. "always" or "unless_trusted" raise HeldForReview (nothing sent) when the email
        must be approved first; see app/services/review_policy.py."""
        # Both checks run before anything touches SMTP and neither marks the lead as bounced.
        if not SenderService.can_email(lead): raise SuppressedLeadError(f"Lead {lead.id} must not be emailed (opted out, bounced or invalid)")
        ComplianceService.require_identity()
        # Every workspace sends as the same company, so an opt-out or a bounce recorded in one
        # workspace holds in all of them.
        if await SenderService._suppressed_anywhere(lead.email, db): raise SuppressedLeadError(f"{lead.email} opted out or bounced in another workspace")
        entry = await SuppressionService.blocked(lead.email, lead.workspace_id, db)
        if entry: raise SuppressedLeadError(f"{lead.email} is on the suppression list ({entry.kind} {entry.value}, {entry.reason})")
        verdict = jurisdiction.apply(lead) if first_contact else jurisdiction.decide(lead)
        if first_contact and not verdict.allowed:
            await AuditService.record(db, lead.workspace_id, "send_refused", lead=lead, campaign_id=campaign_id, country=verdict.country,
                                      country_from=verdict.country_from, reason=verdict.reason)
            await db.commit(); raise RefusedByLaw(verdict.reason)
        why = jurisdiction.footer_lines(lead, verdict, settings.company_name.strip()) if first_contact else []
        if paced: await PacingService.hold_company_slot(lead, db)
        mailbox = await MailboxService.get_available_mailbox(lead.workspace_id, db, prefer=prefer_sender)
        if mailbox:
            sender = mailbox.email; sh, sp = mailbox.smtp_host, mailbox.smtp_port; su, pw = mailbox.smtp_user, mailbox.smtp_password
        elif await MailboxService.has_mailboxes(lead.workspace_id, db):
            # Full mailboxes must not spill over into the default account: that would hide the cap.
            raise DailyCapReached("Every mailbox of this workspace has reached its daily limit")
        else:
            sender = settings.smtp_user; sh, sp = settings.smtp_host, settings.smtp_port; su, pw = settings.smtp_user, settings.smtp_password
        # Review before sending: stop here, before anything is added to the email, when a person must approve it first.
        await review_policy.check(sender, review, db)
        extra = {k: v for k, v in (log_fields or {}).items() if k in ("evidence_id", "evidence_url", "claim_check", "step_type")}
        extra.update(jurisdiction=verdict.country, legal_basis=verdict.basis if first_contact else "reply")
        tracking_id = str(uuid.uuid4())
        spam_check = SpamPrevention.calculate_spam_score(subject, body_text)
        if not spam_check["pass"]: logger.warning("Spam warning for lead %s: score=%s", lead.id, spam_check["score"])
        body_html = SenderService._inject_tracking(body_html, tracking_id)
        body_html = ComplianceService.inject_compliance_footer(body_html, str(lead.id), why)
        unsubscribe_url = ComplianceService.unsubscribe_url(str(lead.id))
        reasons = "".join(f"{html.unescape(line)}\n" for line in why)
        body_text = f"{body_text}\n\n--\n{reasons}{settings.company_name.strip()}\n{settings.company_address.strip()}\nUnsubscribe: {unsubscribe_url}"
        msg = MIMEMultipart("alternative")
        msg["To"] = lead.email; msg["Subject"] = subject; msg["Message-ID"] = message_id_for(tracking_id); msg["Date"] = formatdate(localtime=False)
        msg["List-Unsubscribe"] = f"<{unsubscribe_url}>"; msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        if in_reply_to: msg["In-Reply-To"] = in_reply_to; msg["References"] = in_reply_to
        msg["From"] = sender
        await SenderService._hold_daily_slot(sender, mailbox, db)
        msg.attach(MIMEText(body_text, "plain")); msg.attach(MIMEText(body_html, "html"))
        loop = asyncio.get_event_loop()
        try:
            await loop.run_in_executor(None, functools.partial(sync_retry,SenderService._smtp_send, msg, sh, sp, su, pw, retry_config=RetryConfig(max_retries=3, base_delay=2.0), circuit_breaker_name="smtp", retryable_exceptions=(smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, ConnectionError, TimeoutError), breaker_ignore=(smtplib.SMTPRecipientsRefused,)))
        except smtplib.SMTPRecipientsRefused as e:
            # The receiving server refused this address. A permanent refusal means the address is
            # dead. A temporary one is counted, and the third suppresses the lead.
            code, reason = next(iter(e.recipients.values()), (550, b""))
            kind = classify_smtp(code, reason)
            EMAILS_SENT.labels(status="failed").inc(); EMAILS_BOUNCED.inc()
            db.add(EmailLog(workspace_id=lead.workspace_id, lead_id=lead.id, campaign_id=campaign_id, subject=subject, body_html=body_html, body_text=body_text,
                sent_from=sender, bounced=True, bounce_type=kind, **extra))
            suppressed = await apply_bounce(lead, kind, db); await db.commit()
            if kind == SOFT and not suppressed: raise SoftBounce(f"{lead.email} refused for now ({code}), soft bounce {lead.soft_bounces}") from e
            raise
        except Exception:
            # Our side failed (login, network, breaker open). The lead is fine and can be retried.
            EMAILS_SENT.labels(status="failed").inc(); raise
        EMAILS_SENT.labels(status="success").inc()
        try:
            log = EmailLog(workspace_id=lead.workspace_id, lead_id=lead.id, campaign_id=campaign_id, subject=subject, body_html=body_html, body_text=body_text,
                sent_from=sender, message_id=msg["Message-ID"], sent_at=datetime.now(timezone.utc), **extra)
            db.add(log)
            if lead.status != LeadStatus.REPLIED: lead.status = LeadStatus.CONTACTED
            if mailbox: mailbox.sent_today += 1
            # Recorded in the same transaction as the send log, so the record has exactly the emails that went out.
            await AuditService.record(db, lead.workspace_id, "email_sent", lead=lead, message_id=log.message_id, subject=subject, sent_from=sender,
                campaign_id=campaign_id, country=verdict.country, basis=extra["legal_basis"], step=extra.get("step_type"), evidence_url=extra.get("evidence_url"))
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
            limit = MailboxService.effective_limit(mailbox)
            if mailbox.sent_today >= limit: raise DailyCapReached(f"{sender} has reached today's limit of {limit}")
            return
        # The default SMTP account has no mailbox row, so its count comes from today's send log (UTC day).
        # Refused attempts have no Message-ID and do not use up the allowance.
        day_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        sent = (await db.execute(select(func.count(EmailLog.id)).where(EmailLog.sent_from == sender, EmailLog.sent_at >= day_start, EmailLog.message_id.isnot(None)))).scalar() or 0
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
