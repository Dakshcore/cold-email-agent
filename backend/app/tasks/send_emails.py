import asyncio, random, time
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session
from app.services.lead_service import LeadService
from app.services.email_generator import EmailGenerator
from app.services.sender_service import SenderService
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead
from sqlalchemy import select
from datetime import datetime, timezone

@celery_app.task
def send_campaign_emails(campaign_id: str):
    async def _run():
        async with async_session() as db:
            result = await db.execute(select(Campaign).where(Campaign.id == campaign_id))
            campaign = result.scalar_one_or_none()
            if not campaign: return
            leads = await LeadService.get_verified_leads(db, limit=50)
            generator = EmailGenerator(); sender = SenderService()
            for lead in leads:
                email_content = await generator.generate_personalized_email(lead, campaign)
                try:
                    await sender.send_email(lead=lead, campaign_id=campaign.id, subject=email_content["subject"], body_html=email_content["body_html"], body_text=email_content["body_text"], db=db)
                    cl = CampaignLead(campaign_id=campaign.id, lead_id=lead.id, current_step=1, last_contacted_at=datetime.now(timezone.utc), next_contact_at=datetime.now(timezone.utc))
                    db.add(cl); await db.commit()
                except Exception as e: print(f"Failed: {e}")
                time.sleep(random.randint(30, 180))
    asyncio.run(_run())
