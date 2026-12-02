import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, func
from app.models.mailbox import Mailbox

class MailboxService:
    @staticmethod
    async def get_available_mailbox(workspace_id: uuid.UUID, db: AsyncSession):
        result = await db.execute(select(Mailbox).where(Mailbox.workspace_id == workspace_id, Mailbox.active == True, Mailbox.sent_today < Mailbox.daily_limit).order_by(Mailbox.sent_today.asc()))
        return result.scalars().first()

    @staticmethod
    async def has_mailboxes(workspace_id: uuid.UUID, db: AsyncSession) -> bool:
        return bool((await db.execute(select(func.count(Mailbox.id)).where(Mailbox.workspace_id == workspace_id, Mailbox.active == True))).scalar())

    @staticmethod
    async def reset_daily_counts(db: AsyncSession):
        await db.execute(update(Mailbox).values(sent_today=0)); await db.commit()
