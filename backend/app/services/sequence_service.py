import asyncio, logging, random
from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.config import settings
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead
from app.models.lead import Lead, LeadStatus
from app.services.email_generator import EmailGenerator
from app.services.sender_service import SenderService

logger = logging.getLogger("cold_email_agent")

async def pause_between_emails():
    low = max(0, settings.min_delay_between_emails); high = max(low, settings.max_delay_between_emails)
    if high > 0: await asyncio.sleep(random.uniform(low, high))

class SequenceService:
    @staticmethod
    async def process_sequences(db: AsyncSession):
        now = datetime.now(timezone.utc)
        result = await db.execute(select(CampaignLead).where(CampaignLead.active == True, CampaignLead.next_contact_at <= now))
        due_leads = result.scalars().all()
        generator = EmailGenerator(); sender = SenderService(); sent_any = False
        for cl in due_leads:
            campaign = await db.get(Campaign, cl.campaign_id); lead = await db.get(Lead, cl.lead_id)
            if not campaign or not lead: continue
            # A follow-up never goes to someone who opted out, bounced or already replied.
            if not SenderService.can_email(lead) or lead.status == LeadStatus.REPLIED:
                cl.active = False; await db.commit(); continue
            steps = campaign.sequence_steps
            if not steps or cl.current_step > len(steps): cl.active = False; await db.commit(); continue
            step = steps[cl.current_step - 1]
            if sent_any: await pause_between_emails()
            email_content = await generator.generate_personalized_email(lead, campaign)
            if step.get("subject_template"): email_content["subject"] = step["subject_template"]
            if step.get("body_template"): email_content["body_text"] = step["body_template"]; email_content["body_html"] = f"<p>{step['body_template']}</p>"
            try:
                await sender.send_email(lead=lead, campaign_id=campaign.id, subject=email_content["subject"], body_html=email_content["body_html"], body_text=email_content["body_text"], db=db)
                sent_any = True
                cl.current_step += 1; cl.last_contacted_at = now
                if cl.current_step <= len(steps): cl.next_contact_at = now + timedelta(days=steps[cl.current_step - 1].get("delay_days", 3))
                else: cl.active = False
                await db.commit()
            except Exception as e:
                logger.warning("Sequence email failed: %s", e)
