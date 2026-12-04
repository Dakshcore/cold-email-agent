import asyncio, imaplib, email, logging, re
from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead
from app.models.review_queue import ReviewQueue
from app.services.meeting_service import MeetingService
from app.services.email_generator import EmailGenerator
from app.models.email_log import EmailLog
from app.models.lead import Lead, LeadStatus
from app.models.mailbox import Mailbox
from app.config import settings
from app.services.compliance_service import ComplianceService
from app.services.retry_service import sync_retry, RetryConfig
from app.services.observability import EMAILS_REPLIED, EMAILS_BOUNCED
from app.services.bounce import classify_report, apply_bounce
from app.services.deliverability_service import DeliverabilityService

logger = logging.getLogger("cold_email_agent")

CLASSES = ("positive", "negative", "out_of_office", "wrong_person", "neutral")
# These phrases always mean "stop", whatever a model says about the rest of the reply.
OPT_OUT = re.compile(r"\b(unsubscribe|remove me|take me off|stop (e-?mailing|contacting|sending|messaging)|do not (contact|e-?mail)|don'?t (contact|e-?mail)|not interested|no longer interested|opt(ing)? out)\b", re.I)
# Used only when no model is available or it fails. They never override an opt-out.
WRONG_PERSON = re.compile(r"\b(wrong person|not the right (person|contact)|no longer (work|with)|(have|has) left (the company|\w+)|you (should|could|might want to) (talk|speak|reach out) to|better (person|contact) (for|would be))\b", re.I)
POSITIVE = re.compile(r"\b(sounds (good|great|interesting)|i'?m interested|(we|i) would be interested|let'?s (talk|chat|meet|set up|schedule|find a time)|happy to (chat|talk|meet|hop on)|book a (call|time)|send (me |over )?(a |an |the )?(link|invite|times)|what times?|when are you free)\b", re.I)
MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}
OUT_OF_OFFICE = re.compile(r"\b(out of (the )?office|on (annual |parental |sick )?leave|on vacation|auto(matic)?[- ]?reply|away until)\b", re.I)

class ReplyHandler:
    @staticmethod
    async def check_replies(db: AsyncSession) -> int:
        """Read the default inbox and the inbox of every connected mailbox. Replies and bounce
        reports go to whichever address sent the email, so all of them have to be read.
        Returns how many inboxes were read."""
        user = settings.imap_user or settings.smtp_user; password = settings.imap_password or settings.smtp_password
        boxes = {}
        if settings.imap_host and user: boxes[(settings.imap_host.lower(), 993, user.lower())] = (settings.imap_host, 993, user, password, True)
        for m in (await db.execute(select(Mailbox).where(Mailbox.imap_host.isnot(None)).order_by(Mailbox.created_at))).scalars().all():
            boxes.setdefault((m.imap_host.lower(), m.imap_port or 993, m.smtp_user.lower()), (m.imap_host, m.imap_port or 993, m.smtp_user, m.smtp_password, False))
        read = 0
        for host, port, who, secret, default in boxes.values():
            try: await ReplyHandler._read_inbox(host, port, who, secret, default, db); read += 1
            except Exception as e: await db.rollback(); logger.warning("Reply check error for %s: %s", who, e)
        return read

    @staticmethod
    async def _read_inbox(host: str, port: int, user: str, password: str, default: bool, db: AsyncSession):
        # One mailbox that cannot be reached must not open the breaker for the default inbox.
        mail = sync_retry(lambda: imaplib.IMAP4_SSL(host, port), retry_config=RetryConfig(max_retries=2, base_delay=5.0), circuit_breaker_name="imap") if default else imaplib.IMAP4_SSL(host, port)
        mail.login(user, password); mail.select("inbox")
        status, messages = mail.search(None, "(UNSEEN)")
        if status != "OK": mail.logout(); return
        for num in messages[0].split():
            # PEEK leaves the message unread, so mail that is not a reply to us stays untouched.
            status, data = mail.fetch(num, "(BODY.PEEK[])")
            if status != "OK" or not data or not isinstance(data[0], tuple): continue
            msg = email.message_from_bytes(data[0][1])
            if await DeliverabilityService.ingest_dmarc_email(msg, db):
                # A DMARC report for one of our sending domains: stored, nothing else to do with it.
                mail.store(num, "+FLAGS", "\\Seen"); continue
            kind, bounced_ids = classify_report(msg)
            if bounced_ids:
                # A bounce report from a mail server. A hard bounce stops all mail to the address,
                # a soft one is counted and the third does the same.
                result = await db.execute(select(EmailLog).where(EmailLog.message_id.in_(bounced_ids)).order_by(EmailLog.sent_at.desc()))
                log = result.scalars().first()
                if log:
                    if not log.bounced:
                        log.bounced = True; log.bounce_type = kind; EMAILS_BOUNCED.inc()
                        lead = await db.get(Lead, log.lead_id)
                        if lead: await apply_bounce(lead, kind, db)
                    await db.commit()
                    mail.store(num, "+FLAGS", "\\Seen")
                continue
            ids = re.findall(r"<[^<>\s]+>", f"{msg.get('In-Reply-To', '')} {msg.get('References', '')}")
            if not ids: continue
            # An answer to a warmup email, written by another of our own mailboxes. Reading it is part of the warmup.
            if any(i.endswith("@warmup.coldemail.local>") for i in ids): mail.store(num, "+FLAGS", "\\Seen"); continue
            result = await db.execute(select(EmailLog).where(EmailLog.message_id.in_(ids)).order_by(EmailLog.sent_at.desc()))
            original_log = result.scalars().first()
            if not original_log: continue
            body = ReplyHandler._get_email_body(msg)
            classification = await ReplyHandler.classify(body)
            lead = await db.get(Lead, original_log.lead_id)
            if not original_log.replied: original_log.replied = True; EMAILS_REPLIED.inc()
            # An auto-reply must not hide a real answer that came first.
            if classification != "out_of_office" or not original_log.reply_class: original_log.reply_class = classification
            if lead and classification == "out_of_office":
                # They are away: the next follow-up waits until the day after they are back.
                back = ReplyHandler.return_date(body, datetime.now(timezone.utc))
                await db.execute(update(CampaignLead).where(CampaignLead.lead_id == lead.id, CampaignLead.active == True, CampaignLead.next_contact_at.isnot(None),
                    CampaignLead.next_contact_at < back).values(next_contact_at=back).execution_options(synchronize_session=False))
            if lead and classification in ("positive", "wrong_person"): await ReplyHandler.draft_answer(lead, original_log, msg, classification, db)
            if lead and classification != "out_of_office":
                # Any real reply ends the automatic follow-ups. A person takes over from here.
                await ComplianceService.stop_sequences(lead.id, db)
                if classification == "negative": lead.do_not_contact = True; lead.status = LeadStatus.UNSUBSCRIBED
                elif lead.status != LeadStatus.UNSUBSCRIBED: lead.status = LeadStatus.REPLIED
            await db.commit()
            mail.store(num, "+FLAGS", "\\Seen")
        mail.close(); mail.logout()

    @staticmethod
    def return_date(body: str, now: datetime) -> datetime:
        """The day after the date an out-of-office reply says they are back, or a week from now when it gives none."""
        own = "\n".join(l for l in body.splitlines() if not l.lstrip().startswith(">"))
        fallback = now + timedelta(days=7)
        for m in re.finditer(r"\b(?:back|return(?:ing)?|returns|until|away till|till)\b(.{0,40})", own, re.I | re.S):
            text = m.group(1); day = None
            iso = re.search(r"\b(20\d\d)-(\d\d)-(\d\d)\b", text)
            dm = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([A-Za-z]{3,9})\.?(?:,?\s+(20\d\d))?", text)
            md = re.search(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(20\d\d))?", text)
            try:
                if iso: day = datetime(int(iso[1]), int(iso[2]), int(iso[3]), tzinfo=timezone.utc)
                elif dm and dm[2][:3].lower() in MONTHS: day = datetime(int(dm[3] or now.year), MONTHS[dm[2][:3].lower()], int(dm[1]), tzinfo=timezone.utc); guessed = not dm[3]
                elif md and md[1][:3].lower() in MONTHS: day = datetime(int(md[3] or now.year), MONTHS[md[1][:3].lower()], int(md[2]), tzinfo=timezone.utc); guessed = not md[3]
            except ValueError: day = None
            if day is None: continue
            # "back 3 January" written in December means next year.
            if not iso and guessed and day < now - timedelta(days=1): day = day.replace(year=day.year + 1)
            if now - timedelta(days=1) <= day <= now + timedelta(days=90): return day + timedelta(days=1)
        return fallback

    @staticmethod
    async def draft_answer(lead: Lead, log: EmailLog, msg, kind: str, db: AsyncSession):
        """Put an answer in the review queue: the calendar link for a yes, a referral ask for "wrong person".
        Nothing is sent until a person approves it, and it goes in the same thread as their reply."""
        reply_id = (msg.get("Message-ID") or "").strip() or None
        if not log.campaign_id: return
        if reply_id and (await db.execute(select(ReviewQueue.id).where(ReviewQueue.in_reply_to == reply_id))).first(): return
        campaign = await db.get(Campaign, log.campaign_id)
        name = lead.first_name or "there"; sign = campaign.sender_name if campaign else ""
        if kind == "positive":
            link = await MeetingService.generate_booking_link(lead)
            ask = f"Here is a link to pick a time that suits you: {link}" if link else "Which days and times work for you next week? I will send an invite."
            body = f"Hi {name},\n\nThanks for getting back to me. {ask}\n\n{sign}".strip()
            review_kind = "booking"
        else:
            body = f"Hi {name},\n\nThanks for letting me know. Who would be the right person to talk to about this? A name is plenty.\n\n{sign}".strip()
            review_kind = "referral"
        subject = msg.get("Subject") or log.subject
        subject = subject if subject.lower().startswith("re:") else f"Re: {subject}"
        import html as _html
        db.add(ReviewQueue(lead_id=lead.id, campaign_id=log.campaign_id, subject=subject[:500], body_text=body,
            body_html="".join(f"<p>{_html.escape(p).replace(chr(10), '<br>')}</p>" for p in body.split("\n\n")),
            status="pending", kind=review_kind, in_reply_to=reply_id))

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
        label = None
        if settings.anthropic_api_key:
            try: label = await ReplyHandler._classify_reply(body)
            except Exception as e: logger.warning("Reply classification failed, using the keyword rules: %s", e)
        if label is None: return ReplyHandler._soft_heuristic(body)
        label = re.sub(r"[^a-z_]", "", str(label).strip().lower().replace(" ", "_"))
        return label if label in CLASSES else "neutral"

    @staticmethod
    def _soft_heuristic(body: str) -> str:
        own = "\n".join(l for l in body.splitlines() if not l.lstrip().startswith(">"))
        if WRONG_PERSON.search(own): return "wrong_person"
        if POSITIVE.search(own): return "positive"
        return "neutral"

    @staticmethod
    async def _classify_reply(body: str) -> str:
        if not settings.anthropic_api_key: return "neutral"
        from anthropic import Anthropic
        client = Anthropic(api_key=settings.anthropic_api_key)
        prompt = f"Classify this reply to a cold email as one of: positive, negative, out_of_office, wrong_person, neutral.\nReply:\n{body[:4000]}\nReturn only the classification word."
        response = await asyncio.to_thread(client.messages.create, model=settings.anthropic_model, max_tokens=1024, messages=[{"role":"user","content":prompt}])
        return "".join(b.text for b in response.content if getattr(b, "type", "text") == "text").strip().lower()
