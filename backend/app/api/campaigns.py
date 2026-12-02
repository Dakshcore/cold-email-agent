from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.middleware.auth import workspace_id
from app.models.campaign import Campaign
from app.schemas.campaign import CampaignCreate, CampaignResponse
from app.tasks.send_emails import send_campaign_emails
from app.services.compliance_service import ComplianceService
import uuid

router = APIRouter()

async def own_campaign(campaign_id: uuid.UUID, ws: uuid.UUID, db: AsyncSession) -> Campaign:
    """The campaign, if it belongs to the caller's workspace. Someone else's campaign looks the same as a missing one."""
    campaign = await db.get(Campaign, campaign_id)
    if not campaign or campaign.workspace_id != ws: raise HTTPException(status_code=404, detail="Campaign not found")
    return campaign

@router.post("/", response_model=CampaignResponse)
async def create_campaign(data: CampaignCreate, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    campaign = Campaign(workspace_id=ws, name=data.name, subject_template=data.subject_template, body_template=data.body_template, sender_name=data.sender_name, sender_email=data.sender_email, sequence_steps=data.sequence_steps)
    db.add(campaign); await db.commit(); await db.refresh(campaign)
    return campaign

@router.get("/", response_model=list[CampaignResponse])
async def list_campaigns(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Campaign).where(Campaign.workspace_id == ws).order_by(Campaign.created_at.desc()))
    return result.scalars().all()

@router.post("/{campaign_id}/send")
async def trigger_campaign(campaign_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    await own_campaign(campaign_id, ws, db)
    problem = ComplianceService.send_blocker()
    if problem: raise HTTPException(status_code=400, detail=problem)
    task = send_campaign_emails.delay(str(campaign_id))
    return {"task_id":task.id}
