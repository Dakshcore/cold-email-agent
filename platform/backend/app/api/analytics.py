from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.middleware.auth import workspace_id
from app.api.campaigns import own_campaign
from app.services.analytics_service import AnalyticsService
import uuid

router = APIRouter()

@router.get("/dashboard")
async def dashboard_stats(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)): return await AnalyticsService.get_dashboard_stats(ws, db)

@router.get("/campaign/{campaign_id}")
async def campaign_performance(campaign_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    await own_campaign(campaign_id, ws, db)
    return await AnalyticsService.get_campaign_performance(campaign_id, db)

@router.get("/funnel")
async def funnel_data(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)): return await AnalyticsService.get_funnel_data(ws, db)
