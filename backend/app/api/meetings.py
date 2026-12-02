from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.meeting_service import MeetingService
from app.models.lead import Lead
import uuid
from datetime import datetime, timezone

router = APIRouter()

@router.get("/suggest/{lead_id}")
async def suggest_times(lead_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    lead = await db.get(Lead, lead_id)
    if not lead: raise HTTPException(status_code=404, detail="Lead not found")
    return await MeetingService.suggest_times(lead)

@router.post("/book")
async def book_meeting(lead_id: uuid.UUID, campaign_id: uuid.UUID | None = None, scheduled_at: str = None, db: AsyncSession = Depends(get_db)):
    if not await db.get(Lead, lead_id): raise HTTPException(status_code=404, detail="Lead not found")
    try: dt = datetime.fromisoformat(scheduled_at) if scheduled_at else datetime.now(timezone.utc)
    except ValueError: raise HTTPException(status_code=400, detail="scheduled_at must be an ISO date and time")
    if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
    meeting = await MeetingService.book_meeting(lead_id, campaign_id, dt, db)
    return {"id":str(meeting.id),"status":meeting.status}
