import asyncio
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session
from app.services.reply_handler import ReplyHandler

@celery_app.task
def check_replies_task():
    async def _run():
        async with async_session() as db: await ReplyHandler.check_replies(db)
    asyncio.run(_run())
