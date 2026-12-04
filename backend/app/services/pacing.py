"""When an email may reach a lead: inside the campaign's hours on a weekday in the lead's own timezone,
and only while their company has had fewer than MAX_TOUCHES_PER_COMPANY_PER_WEEK emails in the last 7 days."""
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from sqlalchemy import select, func, text
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.models.email_log import EmailLog
from app.models.lead import Lead
from app.services.dns_automation import FREE_MAIL

logger = logging.getLogger("cold_email_agent")

class NotNow(Exception):
    """Nothing was sent: the email has to wait until `retry_at`."""
    def __init__(self, retry_at: datetime, reason: str):
        super().__init__(reason); self.retry_at = retry_at; self.reason = reason

def zone_or_none(name: str | None):
    if not name or not name.strip(): return None
    if name.strip().upper() == "UTC": return timezone.utc
    try: return ZoneInfo(name.strip())
    except (ZoneInfoNotFoundError, ValueError): return None

class PacingService:
    @staticmethod
    def hours(window: str | None) -> tuple[int, int]:
        try: start, end = (int(x) for x in (window or "9-17").split("-", 1))
        except ValueError: start, end = 9, 17
        start, end = max(0, min(23, start)), max(1, min(24, end))
        return (start, end) if start < end else (9, 17)

    @staticmethod
    def next_window(lead, campaign, now: datetime | None = None) -> datetime | None:
        """None while the lead is inside the campaign's hours. Otherwise the next time they are, in UTC."""
        now = now or datetime.now(timezone.utc)
        zone = zone_or_none(getattr(lead, "timezone", None)) or zone_or_none(getattr(campaign, "timezone", None)) or timezone.utc
        start, end = PacingService.hours(getattr(campaign, "send_window", None)); local = now.astimezone(zone)
        if local.weekday() < 5 and start <= local.hour < end: return None
        for day in range(8):
            d = (local + timedelta(days=day)).date()
            candidate = datetime(d.year, d.month, d.day, start, tzinfo=zone)
            if candidate.weekday() < 5 and candidate > local: return candidate.astimezone(timezone.utc)
        return now + timedelta(days=1)

    @staticmethod
    def company_key(lead) -> tuple[str, str]:
        """("domain", "acme.com") for a work address. A free-mail address is its own company."""
        address = (lead.email or "").strip().lower(); domain = address.rsplit("@", 1)[-1]
        return ("email", address) if domain in FREE_MAIL or "@" not in address else ("domain", domain)

    @staticmethod
    async def company_touches(lead, db: AsyncSession, now: datetime) -> list[datetime]:
        kind, key = PacingService.company_key(lead)
        match = func.lower(Lead.email) == key if kind == "email" else func.split_part(func.lower(Lead.email), "@", 2) == key
        rows = await db.execute(select(EmailLog.sent_at).join(Lead, Lead.id == EmailLog.lead_id).where(EmailLog.workspace_id == lead.workspace_id,
            EmailLog.message_id.isnot(None), EmailLog.sent_at >= now - timedelta(days=7), match))
        return sorted(rows.scalars().all())

    @staticmethod
    async def hold_company_slot(lead, db: AsyncSession, now: datetime | None = None):
        """Refuse the send when this company has had its emails for the week. The lock lasts until the
        send is committed, so two campaigns cannot both take the company's last slot."""
        cap = settings.max_touches_per_company_per_week
        if cap <= 0: return
        now = now or datetime.now(timezone.utc); kind, key = PacingService.company_key(lead)
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"company:{lead.workspace_id}:{key}"})
        touches = await PacingService.company_touches(lead, db, now)
        if len(touches) >= cap:
            raise NotNow(touches[len(touches) - cap] + timedelta(days=7, minutes=1), f"{key} has had {len(touches)} emails in the last 7 days (limit {cap})")
