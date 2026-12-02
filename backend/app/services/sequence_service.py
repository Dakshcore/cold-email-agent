import asyncio, logging, random, smtplib
from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from app.config import settings
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead
from app.models.lead import Lead, LeadStatus
from app.services.email_generator import EmailGenerator
from app.services.sender_service import SenderService, DailyCapReached, SentNotRecorded
from app.services.compliance_service import SenderIdentityError
from app.services.locks import still_held

logger = logging.getLogger("cold_email_agent")

async def pause_between_emails():
    low = max(0, settings.min_delay_between_emails); high = max(low, settings.max_delay_between_emails)
    if high > 0: await asyncio.sleep(random.uniform(low, high))

class SequenceService:
    @staticmethod
    async def process_sequences(db: AsyncSession, lock=None):
        now = datetime.now(timezone.utc)
        result = await db.execute(select(CampaignLead).where(CampaignLead.active == True, CampaignLead.next_contact_at <= now))
        due_leads = result.scalars().all()
        generator = EmailGenerator(); attempted = False
        def row(cl_id): return update(CampaignLead).where(CampaignLead.id == cl_id).execution_options(synchronize_session=False)
        for cl in due_leads:
            if not still_held(lock): logger.warning("process_sequences: lost the lock, stopping"); break
            campaign = await db.get(Campaign, cl.campaign_id); lead = await db.get(Lead, cl.lead_id)
            if not campaign or not lead or lead.workspace_id != campaign.workspace_id: continue
            # A follow-up never goes to someone who opted out, bounced or already replied.
            if not SenderService.can_email(lead) or lead.status == LeadStatus.REPLIED:
                cl.active = False; await db.commit(); continue
            steps = campaign.sequence_steps
            if not steps or cl.current_step > len(steps): cl.active = False; await db.commit(); continue
            step_no = cl.current_step; due_at = cl.next_contact_at; step = steps[step_no - 1]
            # Claim this step before sending: clear the due time, and only if nobody else has.
            # Two runs cannot both win, and a worker that dies mid-send leaves the step not due.
            claimed = (await db.execute(row(cl.id).where(CampaignLead.active == True, CampaignLead.current_step == step_no,
                CampaignLead.next_contact_at <= now).values(next_contact_at=None))).rowcount
            await db.commit()
            if not claimed: continue
            if attempted: await pause_between_emails()
            attempted = True
            try:
                email_content = await generator.generate_personalized_email(lead, campaign)
                if step.get("subject_template"): email_content["subject"] = step["subject_template"]
                if step.get("body_template"): email_content["body_text"] = step["body_template"]; email_content["body_html"] = f"<p>{step['body_template']}</p>"
                await SenderService.send_email(lead=lead, campaign_id=campaign.id, subject=email_content["subject"], body_html=email_content["body_html"], body_text=email_content["body_text"], db=db)
            except (smtplib.SMTPRecipientsRefused, SentNotRecorded) as e:
                # Bounced, or sent but not saved: no more follow-ups for this lead.
                logger.warning("Sequence email failed: %s", e)
                try: await db.execute(row(cl.id).values(active=False)); await db.commit()
                except Exception: await db.rollback(); break
                continue
            except Exception as e:
                logger.warning("Sequence email not sent: %s", e)
                # Nothing reached the recipient, so the step becomes due again.
                try: await db.execute(row(cl.id).values(next_contact_at=due_at)); await db.commit()
                except Exception: await db.rollback(); break
                if isinstance(e, (DailyCapReached, SenderIdentityError)): break
                continue
            more = step_no + 1 <= len(steps)
            await db.execute(row(cl.id).values(current_step=step_no + 1, last_contacted_at=now, active=more,
                next_contact_at=now + timedelta(days=steps[step_no].get("delay_days", 3)) if more else None))
            await db.commit()
