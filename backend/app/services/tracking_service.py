"""Open and click tracking, with machine traffic set apart.

Not every pixel load or link follow is a person:
- Apple Mail fetches every image with the user agent "Mozilla/5.0" and nothing more, and with Mail Privacy
  Protection it does so when the message arrives, opened or not. The user agent is the same with protection on
  or off, so an Apple Mail open cannot be told apart from a prefetch: none of them count as human.
- Mail security scanners follow links when the message arrives. A click within BOT_CLICK_SECONDS of the send,
  or a second different link clicked within BOT_CLICK_BURST_SECONDS of another, is taken to be one.
- Scripts and command-line clients (curl, python-requests...) are never a person reading.
Raw counts (opened, clicked) are kept. human_opened and human_clicked count only what is left.
"""
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from app.config import settings
from app.models.email_log import EmailLog
from app.models.tracking import TrackingEvent
from app.services.observability import EMAILS_OPENED, EMAILS_CLICKED

APPLE_MAIL_UA = "Mozilla/5.0"
SCRIPT_UA = re.compile(r"^$|curl|wget|python-requests|python-httpx|python-urllib|aiohttp|go-http-client|okhttp|java/|libwww-perl|httpclient|headless", re.I)


def ua_reason(user_agent: str | None) -> str | None:
    """Why a request with this user agent is not a person, or None."""
    ua = (user_agent or "").strip()
    if ua == APPLE_MAIL_UA: return "apple_mail"
    if SCRIPT_UA.search(ua): return "script"
    return None


def click_reason(user_agent: str | None, sent_at: datetime | None, at: datetime) -> str | None:
    reason = ua_reason(user_agent)
    if reason == "script": return reason
    if sent_at and at - sent_at < timedelta(seconds=settings.bot_click_seconds): return "too_soon"
    return None


class TrackingService:
    @staticmethod
    async def _find(tracking_id: str, db: AsyncSession) -> EmailLog | None:
        # Exact match only. A partial match would let a short guess hit someone else's email.
        result = await db.execute(select(EmailLog).where(EmailLog.message_id == f"<{tracking_id}@coldemail.local>"))
        return result.scalars().first()

    @staticmethod
    async def record_open(tracking_id: str, db: AsyncSession, user_agent: str | None = None):
        log = await TrackingService._find(tracking_id, db)
        if not log: return
        now = datetime.now(timezone.utc); reason = ua_reason(user_agent)
        db.add(TrackingEvent(email_log_id=log.id, kind="open", at=now, user_agent=(user_agent or "")[:300], machine=bool(reason), reason=reason))
        if not log.opened: log.opened = True; log.opened_at = now; EMAILS_OPENED.inc()
        if not reason and not log.human_opened: log.human_opened = True; log.human_opened_at = now
        await db.commit()

    @staticmethod
    async def record_click(tracking_id: str, url: str, db: AsyncSession, user_agent: str | None = None) -> bool:
        """Record the click and say whether it is safe to redirect: the link must be one we sent in that email."""
        log = await TrackingService._find(tracking_id, db)
        if not log or not url.lower().startswith(("http://", "https://")): return False
        if f"?url={quote(url, safe='')}\"" not in (log.body_html or ""): return False
        now = datetime.now(timezone.utc); reason = click_reason(user_agent, log.sent_at, now)
        # A scanner opens every link of the message at once. A different link of the same email clicked just
        # before this one marks both as a burst.
        burst = (await db.execute(select(TrackingEvent).where(TrackingEvent.email_log_id == log.id, TrackingEvent.kind == "click",
            TrackingEvent.url != url, TrackingEvent.at >= now - timedelta(seconds=settings.bot_click_burst_seconds)))).scalars().all()
        if burst:
            reason = reason or "burst"
            for e in burst:
                if not e.machine: e.machine = True; e.reason = "burst"
        db.add(TrackingEvent(email_log_id=log.id, kind="click", at=now, user_agent=(user_agent or "")[:300], url=url[:2000], machine=bool(reason), reason=reason))
        if not log.clicked: log.clicked = True; log.clicked_at = now; EMAILS_CLICKED.inc()
        await db.flush()
        # The human flag follows the events: a burst can take back a click counted a moment ago.
        first_human = (await db.execute(select(TrackingEvent.at).where(TrackingEvent.email_log_id == log.id, TrackingEvent.kind == "click",
            TrackingEvent.machine == False).order_by(TrackingEvent.at).limit(1))).scalar_one_or_none()
        log.human_clicked = first_human is not None; log.human_clicked_at = first_human
        await db.commit()
        return True
