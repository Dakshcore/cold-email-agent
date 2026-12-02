from urllib.parse import quote
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.email_log import EmailLog
from app.services.observability import EMAILS_OPENED, EMAILS_CLICKED
from datetime import datetime, timezone

class TrackingService:
    @staticmethod
    async def _find(tracking_id: str, db: AsyncSession) -> EmailLog | None:
        # Exact match only. A partial match would let a short guess hit someone else's email.
        result = await db.execute(select(EmailLog).where(EmailLog.message_id == f"<{tracking_id}@coldemail.local>"))
        return result.scalars().first()

    @staticmethod
    async def record_open(tracking_id: str, db: AsyncSession):
        log = await TrackingService._find(tracking_id, db)
        if log and not log.opened: log.opened = True; log.opened_at = datetime.now(timezone.utc); EMAILS_OPENED.inc(); await db.commit()

    @staticmethod
    async def record_click(tracking_id: str, url: str, db: AsyncSession) -> bool:
        """Record the click and say whether it is safe to redirect: the link must be one we sent in that email."""
        log = await TrackingService._find(tracking_id, db)
        if not log or not url.lower().startswith(("http://", "https://")): return False
        if f"?url={quote(url, safe='')}\"" not in (log.body_html or ""): return False
        if not log.clicked: log.clicked = True; log.clicked_at = datetime.now(timezone.utc); EMAILS_CLICKED.inc(); await db.commit()
        return True
