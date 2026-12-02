import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from app.models.mailbox import Mailbox

class MailboxService:
    @staticmethod
    async def get_available_mailbox(db: AsyncSession):
        result = await db.execute(select(Mailbox).where(Mailbox.active == True, Mailbox.sent_today < Mailbox.daily_limit).order_by(Mailbox.sent_today.asc()))
        return result.scalars().first()

    @staticmethod
    async def increment_sent_count(mailbox_id: uuid.UUID, db: AsyncSession):
        mailbox = await db.get(Mailbox, mailbox_id)
        if mailbox: mailbox.sent_today += 1; await db.commit()

    @staticmethod
    async def reset_daily_counts(db: AsyncSession):
        await db.execute(update(Mailbox).values(sent_today=0)); await db.commit()
