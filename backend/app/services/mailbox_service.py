import uuid
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, func
from app.config import settings
from app.models.mailbox import Mailbox

class MailboxService:
    @staticmethod
    def ramp_limit(day: int, cap: int) -> int:
        """Emails a warming mailbox may send on a given day: a small start that grows each day up to the cap."""
        return max(0, min(cap, round(settings.warmup_start_per_day * (1 + settings.warmup_growth) ** max(0, day))))

    @staticmethod
    def warmup_day(mailbox, now: datetime | None = None) -> int:
        if not mailbox.warmup_started_at: return 0
        return max(0, ((now or datetime.now(timezone.utc)) - mailbox.warmup_started_at).days)

    @staticmethod
    def effective_limit(mailbox, now: datetime | None = None) -> int:
        """Today's real allowance: the mailbox's own limit, held down by the warmup ramp and by the health throttle."""
        base = mailbox.daily_limit
        if mailbox.warmup_enabled: base = MailboxService.ramp_limit(MailboxService.warmup_day(mailbox, now), base)
        if base <= 0: return 0
        return max(1, int(base * min(1.0, max(0.0, mailbox.throttle if mailbox.throttle is not None else 1.0))))

    @staticmethod
    async def get_available_mailbox(workspace_id: uuid.UUID, db: AsyncSession, prefer: str | None = None):
        """The least-used mailbox with room today. `prefer` comes first when it has room: a thread keeps its sender."""
        result = await db.execute(select(Mailbox).where(Mailbox.workspace_id == workspace_id, Mailbox.active == True).order_by(Mailbox.sent_today.asc()))
        free = [m for m in result.scalars().all() if m.sent_today < MailboxService.effective_limit(m)]
        return next((m for m in free if prefer and m.email.lower() == prefer.lower()), None) or (free[0] if free else None)

    @staticmethod
    async def has_mailboxes(workspace_id: uuid.UUID, db: AsyncSession) -> bool:
        return bool((await db.execute(select(func.count(Mailbox.id)).where(Mailbox.workspace_id == workspace_id, Mailbox.active == True))).scalar())

    @staticmethod
    async def reset_daily_counts(db: AsyncSession):
        await db.execute(update(Mailbox).values(sent_today=0)); await db.commit()
