from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.middleware.auth import workspace_id
from app.api.campaigns import own_campaign
from app.services.meeting_service import MeetingService
from app.models.lead import Lead
import uuid
from datetime import datetime, timezone

router = APIRouter()

async def own_lead(lead_id: uuid.UUID, ws: uuid.UUID, db: AsyncSession) -> Lead:
    lead = await db.get(Lead, lead_id)
    if not lead or lead.workspace_id != ws: raise HTTPException(status_code=404, detail="Lead not found")
    return lead

@router.get("/suggest/{lead_id}")
async def suggest_times(lead_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    return await MeetingService.suggest_times(await own_lead(lead_id, ws, db))

@router.post("/book")
async def book_meeting(lead_id: uuid.UUID, campaign_id: uuid.UUID | None = None, scheduled_at: str = None, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    await own_lead(lead_id, ws, db)
    if campaign_id: await own_campaign(campaign_id, ws, db)
    try: dt = datetime.fromisoformat(scheduled_at) if scheduled_at else datetime.now(timezone.utc)
    except ValueError: raise HTTPException(status_code=400, detail="scheduled_at must be an ISO date and time")
    if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
    meeting = await MeetingService.book_meeting(lead_id, campaign_id, dt, db)
    return {"id":str(meeting.id),"status":meeting.status}
