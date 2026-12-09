from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.lead import Lead, LeadStatus

class IntentTriggers:
    @staticmethod
    async def check_job_changes(db: AsyncSession) -> list[dict]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=90)
        result = await db.execute(select(Lead).where(Lead.status == LeadStatus.CONTACTED, Lead.updated_at < cutoff, Lead.do_not_contact == False).limit(20))
        return [{"lead_id":str(l.id),"trigger_type":"dormant_lead","action":"re_engagement_sequence","email":l.email} for l in result.scalars().all()]
