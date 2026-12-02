from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.email_log import EmailLog
from datetime import datetime, timezone

class TrackingService:
    @staticmethod
    async def record_open(tracking_id: str, db: AsyncSession):
        result = await db.execute(select(EmailLog).where(EmailLog.message_id.like(f"%{tracking_id}%")))
        log = result.scalar_one_or_none()
        if log and not log.opened: log.opened = True; log.opened_at = datetime.now(timezone.utc); await db.commit()

    @staticmethod
    async def record_click(tracking_id: str, db: AsyncSession):
        result = await db.execute(select(EmailLog).where(EmailLog.message_id.like(f"%{tracking_id}%")))
        log = result.scalar_one_or_none()
        if log and not log.clicked: log.clicked = True; log.clicked_at = datetime.now(timezone.utc); await db.commit()
