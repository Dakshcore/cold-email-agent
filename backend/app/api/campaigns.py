from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.middleware.auth import workspace_id
from app.models.campaign import Campaign
from app.schemas.campaign import CampaignCreate, CampaignResponse, CampaignUpdate, ABTestCreate
from app.models.ab_test import ABTest
from app.services.ab_testing_service import ABTestingService
from app.config import settings
from app.tasks.send_emails import send_campaign_emails
from app.services.compliance_service import ComplianceService
from app.services.audit import AuditService
import uuid

router = APIRouter()

async def own_campaign(campaign_id: uuid.UUID, ws: uuid.UUID, db: AsyncSession) -> Campaign:
    """The campaign, if it belongs to the caller's workspace. Someone else's campaign looks the same as a missing one."""
    campaign = await db.get(Campaign, campaign_id)
    if not campaign or campaign.workspace_id != ws: raise HTTPException(status_code=404, detail="Campaign not found")
    return campaign

@router.post("/", response_model=CampaignResponse)
async def create_campaign(data: CampaignCreate, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    campaign = Campaign(workspace_id=ws, name=data.name, subject_template=data.subject_template, body_template=data.body_template, sender_name=data.sender_name, sender_email=data.sender_email,
        sequence_steps=[s.model_dump() for s in data.sequence_steps], send_window=data.send_window, timezone=data.timezone, auto_send=data.auto_send)
    db.add(campaign); await db.commit(); await db.refresh(campaign)
    return campaign

@router.get("/", response_model=list[CampaignResponse])
async def list_campaigns(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Campaign).where(Campaign.workspace_id == ws).order_by(Campaign.created_at.desc()))
    return result.scalars().all()

@router.patch("/{campaign_id}", response_model=CampaignResponse)
async def update_campaign(campaign_id: uuid.UUID, data: CampaignUpdate, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    campaign = await own_campaign(campaign_id, ws, db)
    if data.auto_send is not None and data.auto_send != campaign.auto_send:
        campaign.auto_send = data.auto_send
        await AuditService.record(db, ws, "campaign_updated", campaign_id=str(campaign_id), auto_send=data.auto_send)
    await db.commit(); await db.refresh(campaign)
    return campaign

@router.post("/{campaign_id}/send")
async def trigger_campaign(campaign_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    await own_campaign(campaign_id, ws, db)
    problem = ComplianceService.send_blocker()
    if problem: raise HTTPException(status_code=400, detail=problem)
    task = send_campaign_emails.delay(str(campaign_id))
    return {"task_id":task.id}

def _test_view(test: ABTest | None, metrics: dict | None = None) -> dict | None:
    if test is None: return None
    return {"id": str(test.id), "name": test.name, "status": test.status, "variants": test.variants, "winner": test.winner_variant,
            "p_value": test.p_value, "metrics": metrics, "min_sample": settings.ab_min_sample, "alpha": settings.ab_alpha}

@router.post("/{campaign_id}/ab-test")
async def start_ab_test(campaign_id: uuid.UUID, data: ABTestCreate, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Test the first email: half the new leads get A, half get B. One test at a time per campaign."""
    await own_campaign(campaign_id, ws, db)
    if (await db.execute(select(ABTest.id).where(ABTest.campaign_id == campaign_id, ABTest.status == "running"))).first():
        raise HTTPException(status_code=409, detail="This campaign already has a running test")
    variants = [{"variant": "A", **{k: v for k, v in data.a.model_dump().items() if v.strip()}}, {"variant": "B", **{k: v for k, v in data.b.model_dump().items() if v.strip()}}]
    test = ABTest(campaign_id=campaign_id, name=data.name[:255], test_type="first_email", variants=variants, traffic_split={"A": 0.5, "B": 0.5}, status="running")
    db.add(test); await db.commit()
    return _test_view(test)

@router.get("/{campaign_id}/ab-test")
async def get_ab_test(campaign_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    await own_campaign(campaign_id, ws, db)
    test = (await db.execute(select(ABTest).where(ABTest.campaign_id == campaign_id).order_by(ABTest.created_at.desc()).limit(1))).scalars().first()
    if test is None: return None
    return _test_view(test, await ABTestingService.metrics(test, db))

@router.post("/{campaign_id}/ab-test/check")
async def check_ab_test(campaign_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Run the hourly winner check now."""
    await own_campaign(campaign_id, ws, db)
    test = (await db.execute(select(ABTest).where(ABTest.campaign_id == campaign_id, ABTest.status == "running"))).scalars().first()
    if test is None: raise HTTPException(status_code=404, detail="No running test")
    await ABTestingService.check_winner(test.id, db); await db.refresh(test)
    return _test_view(test, await ABTestingService.metrics(test, db))
