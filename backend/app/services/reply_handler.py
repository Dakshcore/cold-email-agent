import asyncio, imaplib, email, logging, re
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.email_log import EmailLog
from app.models.lead import Lead, LeadStatus
from app.config import settings
from app.services.compliance_service import ComplianceService
from app.services.retry_service import sync_retry, RetryConfig
from app.services.observability import EMAILS_REPLIED, EMAILS_BOUNCED

logger = logging.getLogger("cold_email_agent")

CLASSES = ("positive", "negative", "out_of_office", "wrong_person", "neutral")
# These phrases always mean "stop", whatever a model says about the rest of the reply.
OPT_OUT = re.compile(r"\b(unsubscribe|remove me|take me off|stop (e-?mailing|contacting|sending|messaging)|do not (contact|e-?mail)|don'?t (contact|e-?mail)|not interested|no longer interested|opt(ing)? out)\b", re.I)
OUT_OF_OFFICE = re.compile(r"\b(out of (the )?office|on (annual |parental |sick )?leave|on vacation|auto(matic)?[- ]?reply|away until)\b", re.I)

class ReplyHandler:
    @staticmethod
    async def check_replies(db: AsyncSession):
        user = settings.imap_user or settings.smtp_user; password = settings.imap_password or settings.smtp_password
        try:
            mail = sync_retry(lambda: imaplib.IMAP4_SSL(settings.imap_host), retry_config=RetryConfig(max_retries=2, base_delay=5.0), circuit_breaker_name="imap")
            mail.login(user, password); mail.select("inbox")
            status, messages = mail.search(None, "(UNSEEN)")
            if status != "OK": return
            for num in messages[0].split():
                # PEEK leaves the message unread, so mail that is not a reply to us stays untouched.
                status, data = mail.fetch(num, "(BODY.PEEK[])")
                if status != "OK" or not data or not isinstance(data[0], tuple): continue
                msg = email.message_from_bytes(data[0][1])
                bounced_ids = ReplyHandler._bounced_message_ids(msg)
                if bounced_ids:
                    # A bounce report from a mail server: the address is dead, so stop emailing it.
                    result = await db.execute(select(EmailLog).where(EmailLog.message_id.in_(bounced_ids)).order_by(EmailLog.sent_at.desc()))
                    log = result.scalars().first()
                    if log:
                        if not log.bounced: log.bounced = True; EMAILS_BOUNCED.inc()
                        lead = await db.get(Lead, log.lead_id)
                        if lead:
                            await ComplianceService.stop_sequences(lead.id, db)
                            if lead.status != LeadStatus.UNSUBSCRIBED: lead.status = LeadStatus.BOUNCED
                        await db.commit()
                        mail.store(num, "+FLAGS", "\\Seen")
                    continue
                ids = re.findall(r"<[^<>\s]+>", f"{msg.get('In-Reply-To', '')} {msg.get('References', '')}")
                if not ids: continue
                result = await db.execute(select(EmailLog).where(EmailLog.message_id.in_(ids)).order_by(EmailLog.sent_at.desc()))
                original_log = result.scalars().first()
                if not original_log: continue
                body = ReplyHandler._get_email_body(msg)
                classification = await ReplyHandler.classify(body)
                lead = await db.get(Lead, original_log.lead_id)
                if not original_log.replied: original_log.replied = True; EMAILS_REPLIED.inc()
                if lead and classification != "out_of_office":
                    # Any real reply ends the automatic follow-ups. A person takes over from here.
                    await ComplianceService.stop_sequences(lead.id, db)
                    if classification == "negative": lead.do_not_contact = True; lead.status = LeadStatus.UNSUBSCRIBED
                    elif lead.status != LeadStatus.UNSUBSCRIBED: lead.status = LeadStatus.REPLIED
                await db.commit()
                mail.store(num, "+FLAGS", "\\Seen")
            mail.close(); mail.logout()
        except Exception as e: logger.warning("Reply check error: %s", e)

    @staticmethod
    def _bounced_message_ids(msg) -> list[str]:
        """Message-IDs of the email a delivery report says could not be delivered.
        Empty unless this is a report of a permanent failure (not a delay or a success receipt)."""
        if msg.get_content_type() != "multipart/report" or str(msg.get_param("report-type", "")).lower() != "delivery-status": return []
        failed = False; ids = []
        for part in msg.walk():
            kind = part.get_content_type()
            if kind == "message/delivery-status":
                payload = part.get_payload()
                text = "\n".join(p.as_string() for p in payload) if isinstance(payload, list) else str(payload)
                if re.search(r"^Action:\s*failed", text, re.I | re.M) and re.search(r"^Status:\s*5\.", text, re.I | re.M): failed = True
            elif kind == "message/rfc822":
                payload = part.get_payload()
                original = payload[0] if isinstance(payload, list) and payload else None
                if original is not None and original.get("Message-ID"): ids.append(original["Message-ID"].strip())
            elif kind == "text/rfc822-headers":
                payload = part.get_payload(decode=True)
                text = payload.decode("utf-8", "replace") if payload else str(part.get_payload())
                found = email.message_from_string(text).get("Message-ID")
                if found: ids.append(found.strip())
        return ids if failed else []

    @staticmethod
    def _get_email_body(msg) -> str:
        def decode(part):
            payload = part.get_payload(decode=True)
            if payload is None: return ""
            return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain": return decode(part)
            return ""
        return decode(msg)

    @staticmethod
    def _heuristic(body: str) -> str | None:
        # Only look at what the person wrote, not the quoted original below it.
        own = "\n".join(l for l in body.splitlines() if not l.lstrip().startswith(">"))
        if OPT_OUT.search(own): return "negative"
        if OUT_OF_OFFICE.search(own): return "out_of_office"
        return None

    @staticmethod
    async def classify(body: str) -> str:
        hard = ReplyHandler._heuristic(body)
        if hard: return hard
        try: label = await ReplyHandler._classify_reply(body)
        except Exception as e: logger.warning("Reply classification failed, treating as neutral: %s", e); return "neutral"
        label = re.sub(r"[^a-z_]", "", str(label).strip().lower().replace(" ", "_"))
        return label if label in CLASSES else "neutral"

    @staticmethod
    async def _classify_reply(body: str) -> str:
        if not settings.anthropic_api_key: return "neutral"
        from anthropic import Anthropic
        client = Anthropic(api_key=settings.anthropic_api_key)
        prompt = f"Classify this reply to a cold email as one of: positive, negative, out_of_office, wrong_person, neutral.\nReply:\n{body[:4000]}\nReturn only the classification word."
        response = await asyncio.to_thread(client.messages.create, model=settings.anthropic_model, max_tokens=1024, messages=[{"role":"user","content":prompt}])
        return "".join(b.text for b in response.content if getattr(b, "type", "text") == "text").strip().lower()
