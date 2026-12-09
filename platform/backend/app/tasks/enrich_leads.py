from app.tasks.celery_app import celery_app
from app.database import async_session, run_task
from app.models.lead import Lead, LeadStatus
from app.services.research_service import ResearchService
from sqlalchemy import select

# There is no LinkedIn profile lookup. The Playwright scraper was against LinkedIn's terms, and Proxycurl,
# the API it fell back to, shut down in July 2025. Enrichment is the research step: the lead's company
# website and feed, each fact saved with its source.

@celery_app.task
def enrich_new_leads():
    async def _run():
        async with async_session() as db:
            leads = (await db.execute(select(Lead).where(Lead.status == LeadStatus.VERIFIED).order_by(Lead.created_at).limit(10))).scalars().all()
            for lead in leads:
                # A site that cannot be read just gives no facts; the lead still moves on.
                await ResearchService.research(lead, db)
                lead.status = LeadStatus.ENRICHED; await db.commit()
    run_task(_run)
