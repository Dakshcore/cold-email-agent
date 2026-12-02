from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.analytics_service import AnalyticsService
import uuid

router = APIRouter()

@router.get("/dashboard")
async def dashboard_stats(db: AsyncSession = Depends(get_db)): return await AnalyticsService.get_dashboard_stats(db)

@router.get("/campaign/{campaign_id}")
async def campaign_performance(campaign_id: uuid.UUID, db: AsyncSession = Depends(get_db)): return await AnalyticsService.get_campaign_performance(campaign_id, db)

@router.get("/funnel")
async def funnel_data(db: AsyncSession = Depends(get_db)): return await AnalyticsService.get_funnel_data(db)
