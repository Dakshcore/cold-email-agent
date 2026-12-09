import asyncio
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session, run_task
from app.services.mailbox_service import MailboxService

@celery_app.task
def reset_mailbox_counts():
    async def _run():
        async with async_session() as db: await MailboxService.reset_daily_counts(db)
    run_task(_run)
