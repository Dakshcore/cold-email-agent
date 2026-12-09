import inspect, logging, json, time, uuid
from datetime import datetime, timezone
from contextvars import ContextVar
from functools import wraps
from typing import Callable
from prometheus_client import Counter, Histogram, Gauge
from fastapi import Request, Response

class JsonFormatter(logging.Formatter):
    def format(self, record):
        log_entry = {"timestamp":datetime.now(timezone.utc).isoformat(),"level":record.levelname,"logger":record.name,"message":record.getMessage(),"correlation_id":correlation_id.get()}
        if hasattr(record,"extra_fields"): log_entry.update(record.extra_fields)
        if record.exc_info and record.exc_info[1]: log_entry["exception"] = str(record.exc_info[1])
        return json.dumps(log_entry)

correlation_id: ContextVar[str] = ContextVar("correlation_id", default="")

def setup_logging():
    logger = logging.getLogger("cold_email_agent"); logger.setLevel(logging.INFO)
    handler = logging.StreamHandler(); handler.setFormatter(JsonFormatter()); logger.handlers = [handler]
    return logger

logger = setup_logging()

EMAILS_SENT = Counter("coldemail_emails_sent_total","Total emails sent",["status"])
EMAILS_OPENED = Counter("coldemail_emails_opened_total","Total emails opened")
EMAILS_CLICKED = Counter("coldemail_emails_clicked_total","Total emails clicked")
EMAILS_REPLIED = Counter("coldemail_emails_replied_total","Total replies received")
EMAILS_BOUNCED = Counter("coldemail_emails_bounced_total","Total bounces")
LEADS_IMPORTED = Counter("coldemail_leads_imported_total","Total leads imported")
ENRICHMENT_DURATION = Histogram("coldemail_enrichment_duration_seconds","Enrichment duration")
EMAIL_GENERATION_DURATION = Histogram("coldemail_email_generation_duration_seconds","Email generation duration")
SMTP_SEND_DURATION = Histogram("coldemail_smtp_send_duration_seconds","SMTP send duration")
ACTIVE_CAMPAIGNS = Gauge("coldemail_active_campaigns","Number of active campaigns")
MAILBOX_HEALTH = Gauge("coldemail_mailbox_reputation","Mailbox reputation score",["mailbox"])

def track_latency(metric: Histogram):
    def decorator(func: Callable):
        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            start = time.time()
            try: return await func(*args, **kwargs)
            finally: metric.observe(time.time() - start)
        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            start = time.time()
            try: return func(*args, **kwargs)
            finally: metric.observe(time.time() - start)
        return async_wrapper if inspect.iscoroutinefunction(func) else sync_wrapper
    return decorator

async def observability_middleware(request: Request, call_next):
    cid = request.headers.get("X-Correlation-ID", str(uuid.uuid4())[:8])
    correlation_id.set(cid); start = time.time()
    response: Response = await call_next(request)
    duration = time.time() - start
    logger.info(f"{request.method} {request.url.path} {response.status_code} {duration:.3f}s", extra={"extra_fields":{"method":request.method,"path":request.url.path,"status":response.status_code,"duration":duration,"client_ip":request.client.host if request.client else "unknown"}})
    response.headers["X-Correlation-ID"] = cid
    return response
