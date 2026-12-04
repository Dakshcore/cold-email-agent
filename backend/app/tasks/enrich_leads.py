import asyncio
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session, run_task
from app.models.lead import Lead, LeadStatus
from app.services.enrichment_service import EnrichmentService
from app.services.research_service import ResearchService
from sqlalchemy import select

@celery_app.task
def enrich_new_leads():
    async def _run():
        async with async_session() as db:
            result = await db.execute(select(Lead).where(Lead.status == LeadStatus.VERIFIED).limit(10))
            leads = result.scalars().all()
            if leads:
                enricher = EnrichmentService()
                await enricher.batch_enrich(leads, db)
                # Facts to open the first email with. A site that cannot be read just gives none.
                for lead in leads: await ResearchService.research(lead, db)
    run_task(_run)
