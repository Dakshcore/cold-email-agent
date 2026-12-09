import uuid
from urllib.parse import urlencode
from app.config import settings
from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.meeting import Meeting
from app.models.lead import Lead

class MeetingService:
    @staticmethod
    async def generate_booking_link(lead: Lead) -> str:
        """Prefilled link to the calendar in CALENDLY_URL. Empty when that is not set: there is no link to give."""
        base = settings.calendly_url.strip()
        if not base: return ""
        name = " ".join(p for p in (lead.first_name, lead.last_name) if p)
        return f"{base}{'&' if '?' in base else '?'}{urlencode({'name': name, 'email': lead.email})}"

    @staticmethod
    async def suggest_times(lead: Lead) -> list[dict]:
        now = datetime.now(timezone.utc); suggestions = []
        for i in range(1, 4):
            day_offset = i if now.weekday() + i <= 4 else i + 2
            suggested = now + timedelta(days=day_offset)
            suggested = suggested.replace(hour=15, minute=0, second=0)
            suggestions.append({"date":suggested.strftime("%Y-%m-%d"),"time":suggested.strftime("%H:%M"),"timezone":"UTC"})
        return suggestions

    @staticmethod
    async def book_meeting(lead_id: uuid.UUID, campaign_id: uuid.UUID | None, scheduled_at: datetime, db: AsyncSession) -> Meeting:
        meeting = Meeting(lead_id=lead_id, campaign_id=campaign_id, scheduled_at=scheduled_at, status="scheduled")
        db.add(meeting); await db.commit(); return meeting
