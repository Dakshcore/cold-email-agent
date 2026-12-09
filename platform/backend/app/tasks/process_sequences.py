import logging
from app.tasks.celery_app import celery_app
from app.database import async_session, run_task
from app.services.sequence_service import SequenceService
from app.services.locks import exclusive, Busy

logger = logging.getLogger("cold_email_agent")

@celery_app.task
def process_sequences_task():
    async def _run():
        try:
            # A slow run must not overlap the next hourly one.
            with exclusive("sequences") as lock:
                async with async_session() as db: await SequenceService.process_sequences(db, lock)
        except Busy: logger.info("process_sequences: the previous run is still going")
    run_task(_run)
