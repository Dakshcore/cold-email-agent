import logging
from app.tasks.celery_app import celery_app
from app.database import async_session, run_task
from app.services.reply_handler import ReplyHandler
from app.services.locks import exclusive, Busy

logger = logging.getLogger("cold_email_agent")

@celery_app.task
def check_replies_task():
    async def _run():
        try:
            # Two runs at once would both read the same bounce or reply before either saves it,
            # and count it twice. The scheduled run and a manual one can meet.
            with exclusive("check_replies"):
                async with async_session() as db: return {"inboxes_read": await ReplyHandler.check_replies(db)}
        except Busy:
            logger.info("check_replies: another run is reading the inboxes"); return {"skipped": "already running"}
    return run_task(_run)
