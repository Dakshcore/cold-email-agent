import logging
from app.tasks.celery_app import celery_app
from app.database import async_session, run_task
from app.services.lead_service import LeadService
from app.services.email_generator import EmailGenerator
from app.services.sender_service import SenderService
from app.services.sequence_service import pause_between_emails
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead
from datetime import datetime, timedelta, timezone
import uuid

logger = logging.getLogger("cold_email_agent")

@celery_app.task
def send_campaign_emails(campaign_id: str):
    async def _run():
        async with async_session() as db:
            try: cid = uuid.UUID(str(campaign_id))
            except ValueError: logger.warning("send_campaign_emails: bad campaign id"); return {"sent": 0, "failed": 0}
            campaign = await db.get(Campaign, cid)
            if not campaign: logger.warning("send_campaign_emails: campaign %s not found", cid); return {"sent": 0, "failed": 0}
            # Leads this campaign has not emailed yet. There is no per-campaign lead list:
            # a send goes to every sendable lead, 50 at a time.
            leads = await LeadService.get_sendable_leads(db, campaign.id, limit=50)
            steps = campaign.sequence_steps or []
            generator = EmailGenerator(); sender = SenderService(); sent = failed = 0
            for i, lead in enumerate(leads):
                if i: await pause_between_emails()
                try:
                    email_content = await generator.generate_personalized_email(lead, campaign)
                    await sender.send_email(lead=lead, campaign_id=campaign.id, subject=email_content["subject"], body_html=email_content["body_html"], body_text=email_content["body_text"], db=db)
                    now = datetime.now(timezone.utc)
                    # The first follow-up waits for its own delay. With no steps there is nothing to follow up.
                    cl = CampaignLead(campaign_id=campaign.id, lead_id=lead.id, current_step=1, last_contacted_at=now,
                        next_contact_at=now + timedelta(days=steps[0].get("delay_days", 3)) if steps else None, active=bool(steps))
                    db.add(cl); await db.commit(); sent += 1
                except Exception as e: failed += 1; logger.warning("Campaign email failed: %s", e)
            return {"sent": sent, "failed": failed}
    return run_task(_run)
