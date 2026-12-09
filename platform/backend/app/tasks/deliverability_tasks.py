import logging
from app.tasks.celery_app import celery_app
from app.database import async_session, run_task
from app.services.deliverability_service import DeliverabilityService
from app.services.locks import exclusive, Busy
from app.services.warmup_service import WarmupService

logger = logging.getLogger("cold_email_agent")

@celery_app.task
def warmup_tick():
    """Every 10 minutes: maybe send a warmup email from each warming mailbox, then look at what arrived."""
    async def _run():
        try:
            with exclusive("warmup"):
                async with async_session() as db:
                    sent = await WarmupService.tick(db); seen = await WarmupService.engage(db)
                    return {**sent, "checked": seen}
        except Busy: return {"sent": 0, "skipped": "already running"}
    return run_task(_run)

@celery_app.task
def refresh_mailbox_health():
    """Once a day: recompute every mailbox's health score and throttle."""
    async def _run():
        async with async_session() as db: return await DeliverabilityService.refresh(db)
    return run_task(_run)
