import asyncio
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session, run_task
from app.services.sequence_service import SequenceService

@celery_app.task
def process_sequences_task():
    async def _run():
        async with async_session() as db: await SequenceService.process_sequences(db)
    run_task(_run)
