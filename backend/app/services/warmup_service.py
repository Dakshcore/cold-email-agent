"""Warmup: a new mailbox sends a small, growing number of emails to other inboxes the user owns.
Those inboxes open them, pull them out of the spam folder and answer some, which is what
teaches mail providers that the sender is wanted. Nothing here ever mails a lead."""
import asyncio, imaplib, logging, math, random, re, smtplib, uuid
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText
from email.utils import formatdate
from zoneinfo import ZoneInfo
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.models.mailbox import Mailbox
from app.models.deliverability import WarmupEmail
from app.services.mailbox_service import MailboxService
from app.services.sender_service import SenderService, DailyCapReached

logger = logging.getLogger("cold_email_agent")

TICK_MINUTES = 10
SUBJECTS = ["Notes from this week", "Quick check on the schedule", "Following up on the plan", "Numbers for the report", "Thursday works for me", "Draft is ready to read"]
OPENERS = ["Hi,", "Hello,", "Morning,", "Hi there,"]
LINES = ["I went through the notes and they look fine to me.", "The schedule still works on my side.", "I will send the updated draft later today.",
         "Let me know if anything needs to change.", "The figures match what we talked about.", "Happy to go over it on a call if that is easier."]
REPLIES = ["Thanks, got it.", "Looks good to me, thanks.", "Received, I will read it today.", "Thanks for sending this over."]

class WarmupService:
    @staticmethod
    def seed_addresses() -> list[str]:
        return [a.strip().lower() for a in settings.warmup_seed_addresses.split(",") if a.strip()]

    @staticmethod
    def _local(now: datetime) -> datetime:
        zone = settings.warmup_timezone.strip() or "UTC"
        return now.astimezone(timezone.utc if zone.upper() == "UTC" else ZoneInfo(zone))

    @staticmethod
    def _hours() -> tuple[int, int]:
        try: start, end = (int(x) for x in settings.warmup_hours.split("-", 1))
        except ValueError: start, end = 9, 17
        return max(0, min(23, start)), max(1, min(24, end))

    @staticmethod
    def ticks_left(now: datetime) -> int:
        """How many more times today the warmup task will run inside business hours, counting this run.
        Zero outside them: evenings, nights and weekends."""
        local = WarmupService._local(now); start, end = WarmupService._hours()
        if local.weekday() >= 5 or not start <= local.hour < end: return 0
        return max(1, math.ceil(((end - local.hour) * 60 - local.minute) / TICK_MINUTES))

    @staticmethod
    def target(mailbox, now: datetime) -> int:
        """Warmup emails this mailbox should send today."""
        return min(settings.warmup_max_per_day, MailboxService.ramp_limit(MailboxService.warmup_day(mailbox, now), mailbox.daily_limit))

    @staticmethod
    async def sent_today(mailbox, db: AsyncSession, now: datetime) -> int:
        day_start = WarmupService._local(now).replace(hour=0, minute=0, second=0, microsecond=0)
        return (await db.execute(select(func.count(WarmupEmail.id)).where(WarmupEmail.mailbox_id == mailbox.id, WarmupEmail.sent_at >= day_start))).scalar() or 0

    @staticmethod
    async def partners(mailbox, db: AsyncSession) -> list[str]:
        """Inboxes this mailbox may warm up with: the workspace's other mailboxes, plus WARMUP_SEED_ADDRESSES."""
        own = (await db.execute(select(Mailbox.email).where(Mailbox.workspace_id == mailbox.workspace_id, Mailbox.active == True, Mailbox.id != mailbox.id))).scalars().all()
        return sorted({a.lower() for a in own} | {a for a in WarmupService.seed_addresses() if a != mailbox.email.lower()})

    @staticmethod
    async def tick(db: AsyncSession, now: datetime | None = None, rng=random) -> dict:
        """One scheduled run. Each warming mailbox sends at most one email, with a chance that
        spreads today's target evenly over the hours that are left, so send times are random."""
        now = now or datetime.now(timezone.utc); left = WarmupService.ticks_left(now); sent = 0
        if not left: return {"sent": 0, "reason": "outside warmup hours"}
        result = await db.execute(select(Mailbox).where(Mailbox.active == True, Mailbox.warmup_enabled == True, Mailbox.warmup_paused_reason.is_(None)))
        for mailbox in result.scalars().all():
            remaining = WarmupService.target(mailbox, now) - await WarmupService.sent_today(mailbox, db, now)
            if remaining <= 0 or rng.random() >= remaining / left: continue
            try: sent += 1 if await WarmupService.send_one(mailbox, db, rng) else 0
            except DailyCapReached: await db.rollback()
            except Exception as e: await db.rollback(); logger.warning("Warmup email from %s not sent: %s", mailbox.email, type(e).__name__)
        return {"sent": sent}

    @staticmethod
    async def send_one(mailbox, db: AsyncSession, rng=random) -> WarmupEmail | None:
        to = await WarmupService.partners(mailbox, db)
        if not to: return None
        body = f"{rng.choice(OPENERS)}\n\n{' '.join(rng.sample(LINES, 2))}\n\nThanks"
        msg = MIMEText(body, "plain"); msg["From"] = mailbox.email; msg["To"] = rng.choice(to); msg["Subject"] = rng.choice(SUBJECTS)
        msg["Message-ID"] = f"<{uuid.uuid4()}@warmup.coldemail.local>"; msg["Date"] = formatdate(localtime=False)
        # Warmup counts against the same daily allowance as campaign mail.
        await SenderService._hold_daily_slot(mailbox.email, mailbox, db)
        await asyncio.to_thread(SenderService._smtp_send, msg, mailbox.smtp_host, mailbox.smtp_port, mailbox.smtp_user, mailbox.smtp_password)
        row = WarmupEmail(workspace_id=mailbox.workspace_id, mailbox_id=mailbox.id, sent_from=mailbox.email, sent_to=msg["To"], message_id=msg["Message-ID"], sent_at=datetime.now(timezone.utc))
        db.add(row); mailbox.sent_today += 1; await db.commit(); return row

    # ------------------------------------------------------------------ the receiving side
    @staticmethod
    async def engage(db: AsyncSession, now: datetime | None = None, rng=random) -> dict:
        """Look in the receiving inboxes for warmup mail that has not been checked yet. Record where
        each one landed, move it out of spam, mark it read, and answer some of them."""
        now = now or datetime.now(timezone.utc); out = {"inbox": 0, "spam": 0, "missing": 0, "replied": 0}
        rows = (await db.execute(select(WarmupEmail).where(WarmupEmail.placement.is_(None), WarmupEmail.sent_at >= now - timedelta(days=3)).order_by(WarmupEmail.sent_at))).scalars().all()
        for row in rows:
            receiver = (await db.execute(select(Mailbox).where(Mailbox.workspace_id == row.workspace_id, func.lower(Mailbox.email) == row.sent_to.lower(), Mailbox.active == True))).scalars().first()
            # An address from WARMUP_SEED_ADDRESSES has no login here, so its inbox cannot be read.
            if not receiver: continue
            try: place = await asyncio.to_thread(WarmupService._look, receiver.imap_host, receiver.imap_port, receiver.smtp_user, receiver.smtp_password, row.message_id)
            except Exception as e: logger.warning("Warmup check of %s failed: %s", receiver.email, type(e).__name__); continue
            if place is None:
                # Not there yet. Mail can take a while, so only call it missing after half an hour.
                if now - row.sent_at < timedelta(minutes=30): continue
                place = "missing"
            row.placement = place; row.checked_at = now; row.opened = place != "missing"; out[place] += 1
            await db.commit()
            if place != "missing" and rng.random() < settings.warmup_reply_rate and await WarmupService._reply(receiver, row, db, rng): out["replied"] += 1
        return out

    @staticmethod
    async def _reply(receiver, row, db: AsyncSession, rng) -> bool:
        msg = MIMEText(rng.choice(REPLIES), "plain"); msg["From"] = receiver.email; msg["To"] = row.sent_from; msg["Subject"] = "Re: warmup"
        msg["Message-ID"] = f"<{uuid.uuid4()}@warmup.coldemail.local>"; msg["In-Reply-To"] = row.message_id; msg["References"] = row.message_id; msg["Date"] = formatdate(localtime=False)
        try:
            await SenderService._hold_daily_slot(receiver.email, receiver, db)
            await asyncio.to_thread(SenderService._smtp_send, msg, receiver.smtp_host, receiver.smtp_port, receiver.smtp_user, receiver.smtp_password)
        except (DailyCapReached, smtplib.SMTPException, OSError) as e:
            await db.rollback(); logger.info("Warmup reply from %s skipped: %s", receiver.email, type(e).__name__); return False
        row.replied = True; receiver.sent_today += 1; await db.commit(); return True

    @staticmethod
    def _junk_folder(box) -> str | None:
        status, lines = box.list()
        if status != "OK": return None
        names = []
        for line in lines:
            text = line.decode("utf-8", "replace") if isinstance(line, bytes) else str(line)
            found = re.match(r"\((?P<flags>[^)]*)\)\s+(?:\"[^\"]*\"|NIL)\s+(?P<name>.+)$", text)
            if not found: continue
            name = found.group("name").strip().strip('"')
            if "\\junk" in found.group("flags").lower(): return name
            names.append(name)
        return next((n for n in names if n.lower() in ("junk", "spam", "junk email", "junk e-mail", "bulk mail", "[gmail]/spam")), None)

    @staticmethod
    def _find(box, folder: str, message_id: str):
        if box.select(f'"{folder}"')[0] != "OK": return None
        status, data = box.search(None, "HEADER", "Message-ID", f'"{message_id}"')
        found = data[0].split() if status == "OK" and data and data[0] else []
        return found[-1] if found else None

    @staticmethod
    def _look(host: str, port: int, user: str, password: str, message_id: str) -> str | None:
        """Find one message in an inbox we own. Returns "inbox", "spam" or None when it is not there.
        A message found in spam is moved to the inbox. Either way it ends up marked as read."""
        box = imaplib.IMAP4_SSL(host, port or 993)
        try:
            box.login(user, password)
            num = WarmupService._find(box, "INBOX", message_id)
            if num: box.store(num, "+FLAGS", "\\Seen"); return "inbox"
            junk = WarmupService._junk_folder(box); num = WarmupService._find(box, junk, message_id) if junk else None
            if not num: return None
            if box.copy(num, "INBOX")[0] == "OK":
                box.store(num, "+FLAGS", "\\Deleted"); box.expunge()
                moved = WarmupService._find(box, "INBOX", message_id)
                if moved: box.store(moved, "+FLAGS", "\\Seen")
            return "spam"
        finally:
            try: box.logout()
            except Exception: pass
