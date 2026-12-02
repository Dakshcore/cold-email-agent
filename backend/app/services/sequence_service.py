from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead
from app.models.lead import Lead
from app.services.email_generator import EmailGenerator
from app.services.sender_service import SenderService
import random, time

class SequenceService:
    @staticmethod
    async def process_sequences(db: AsyncSession):
        now = datetime.now(timezone.utc)
        result = await db.execute(select(CampaignLead).where(CampaignLead.active == True, CampaignLead.next_contact_at <= now))
        due_leads = result.scalars().all()
        generator = EmailGenerator(); sender = SenderService()
        for cl in due_leads:
            campaign = await db.get(Campaign, cl.campaign_id); lead = await db.get(Lead, cl.lead_id)
            if not campaign or not lead: continue
            steps = campaign.sequence_steps
            if not steps or cl.current_step > len(steps): cl.active = False; await db.commit(); continue
            step = steps[cl.current_step - 1]
            email_content = await generator.generate_personalized_email(lead, campaign)
            if step.get("subject_template"): email_content["subject"] = step["subject_template"]
            if step.get("body_template"): email_content["body_text"] = step["body_template"]; email_content["body_html"] = f"<p>{step['body_template']}</p>"
            try:
                await sender.send_email(lead=lead, campaign_id=campaign.id, subject=email_content["subject"], body_html=email_content["body_html"], body_text=email_content["body_text"], db=db)
                cl.current_step += 1; cl.last_contacted_at = now
                if cl.current_step <= len(steps): cl.next_contact_at = now + timedelta(days=steps[cl.current_step - 1].get("delay_days", 3))
                else: cl.active = False
                await db.commit()
            except Exception as e: print(f"Failed sequence email: {e}")
            time.sleep(random.randint(30, 180))
