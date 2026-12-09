from celery import Celery
from celery.schedules import crontab
from app.config import settings

celery_app = Celery("cold_email_agent", broker=settings.celery_broker_url, backend=settings.redis_url,
    # Without this the worker starts with no tasks registered and discards every message.
    include=["app.tasks.send_emails", "app.tasks.process_sequences", "app.tasks.enrich_leads", "app.tasks.check_replies",
             "app.tasks.reset_counts", "app.tasks.ab_test_tasks", "app.tasks.intent_tasks", "app.tasks.deliverability_tasks"])
celery_app.conf.update(task_serializer="json", accept_content=["json"], result_serializer="json", timezone="UTC", enable_utc=True)

celery_app.conf.beat_schedule = {
    "process-sequences-every-hour": {"task":"app.tasks.process_sequences.process_sequences_task","schedule":crontab(minute=0)},
    "enrich-leads-every-6-hours": {"task":"app.tasks.enrich_leads.enrich_new_leads","schedule":crontab(minute=0, hour="*/6")},
    "check-replies-every-5-minutes": {"task":"app.tasks.check_replies.check_replies_task","schedule":crontab(minute="*/5")},
    "reset-mailbox-counts-daily": {"task":"app.tasks.reset_counts.reset_mailbox_counts","schedule":crontab(hour=0, minute=0)},
    "warmup-every-10-minutes": {"task":"app.tasks.deliverability_tasks.warmup_tick","schedule":crontab(minute="*/10")},
    # After the midnight reset, so the new throttle applies to the whole day.
    "refresh-mailbox-health-daily": {"task":"app.tasks.deliverability_tasks.refresh_mailbox_health","schedule":crontab(hour=0, minute=10)},
    "check-ab-test-winners-hourly": {"task":"app.tasks.ab_test_tasks.check_ab_test_winners","schedule":crontab(minute=30)},
    "check-intent-triggers-daily": {"task":"app.tasks.intent_tasks.check_intent_triggers","schedule":crontab(hour=8, minute=0)},
}
