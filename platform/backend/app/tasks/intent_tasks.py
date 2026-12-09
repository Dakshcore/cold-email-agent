import asyncio
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session, run_task
from app.services.intent_triggers import IntentTriggers

@celery_app.task
def check_intent_triggers():
    async def _run():
        async with async_session() as db:
            job_changes = await IntentTriggers.check_job_changes(db)
            if job_changes: print(f"Found {len(job_changes)} dormant leads to re-engage")
    run_task(_run)
