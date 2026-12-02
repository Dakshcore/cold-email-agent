import asyncio
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session, run_task
from app.services.reply_handler import ReplyHandler

@celery_app.task
def check_replies_task():
    async def _run():
        async with async_session() as db: await ReplyHandler.check_replies(db)
    run_task(_run)
