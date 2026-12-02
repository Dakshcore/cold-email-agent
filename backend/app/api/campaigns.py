from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.models.campaign import Campaign
from app.schemas.campaign import CampaignCreate, CampaignResponse
from app.tasks.send_emails import send_campaign_emails
from app.services.compliance_service import ComplianceService
import uuid

router = APIRouter()

@router.post("/", response_model=CampaignResponse)
async def create_campaign(data: CampaignCreate, db: AsyncSession = Depends(get_db)):
    campaign = Campaign(name=data.name, subject_template=data.subject_template, body_template=data.body_template, sender_name=data.sender_name, sender_email=data.sender_email, sequence_steps=data.sequence_steps)
    db.add(campaign); await db.commit(); await db.refresh(campaign)
    return campaign

@router.get("/", response_model=list[CampaignResponse])
async def list_campaigns(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Campaign).order_by(Campaign.created_at.desc()))
    return result.scalars().all()

@router.post("/{campaign_id}/send")
async def trigger_campaign(campaign_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    if not await db.get(Campaign, campaign_id): raise HTTPException(status_code=404, detail="Campaign not found")
    if not ComplianceService.identity_configured(): raise HTTPException(status_code=400, detail="Set COMPANY_NAME and COMPANY_ADDRESS before sending")
    task = send_campaign_emails.delay(str(campaign_id))
    return {"task_id":task.id}
