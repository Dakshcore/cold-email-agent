import logging, smtplib, uuid
from datetime import datetime, timedelta, timezone
from sqlalchemy import delete, update
from sqlalchemy.dialects.postgresql import insert
from app.tasks.celery_app import celery_app
from app.database import async_session, run_task
from app.services.lead_service import LeadService
from app.services.email_generator import EmailGenerator
from app.services.sender_service import SenderService, DailyCapReached, SentNotRecorded, SuppressedLeadError
from app.services.compliance_service import SenderIdentityError
from app.services.sequence_service import pause_between_emails
from app.services.locks import exclusive, still_held, Busy
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead

logger = logging.getLogger("cold_email_agent")

@celery_app.task
def send_campaign_emails(campaign_id: str):
    async def _run():
        try: cid = uuid.UUID(str(campaign_id))
        except ValueError: logger.warning("send_campaign_emails: bad campaign id"); return {"sent": 0, "failed": 0}
        try:
            # One run per campaign at a time. A second click on Send, or a retried task, stops here.
            with exclusive(f"campaign:{cid}") as lock:
                async with async_session() as db: return await _send(cid, lock, db)
        except Busy:
            logger.info("send_campaign_emails: campaign %s is already being sent", cid); return {"sent": 0, "failed": 0, "skipped": "already running"}
    return run_task(_run)

async def _send(cid, lock, db):
    campaign = await db.get(Campaign, cid)
    if not campaign: logger.warning("send_campaign_emails: campaign %s not found", cid); return {"sent": 0, "failed": 0}
    # Leads of this workspace that the campaign has not emailed yet. There is no per-campaign
    # lead list: a send goes to every sendable lead, 50 at a time.
    leads = await LeadService.get_sendable_leads(db, campaign, limit=50)
    steps = campaign.sequence_steps or []
    generator = EmailGenerator(); sent = failed = 0; attempted = False
    for lead in leads:
        if not still_held(lock): logger.warning("send_campaign_emails: lost the lock on campaign %s, stopping", cid); break
        # Claim the lead before anything is sent. The unique (campaign, lead) row is what stops
        # a second email: if a worker dies mid-send the claim stays and the lead is not emailed again.
        claim_id = (await db.execute(insert(CampaignLead).values(id=uuid.uuid4(), campaign_id=campaign.id, lead_id=lead.id, current_step=1, active=False)
            .on_conflict_do_nothing(index_elements=["campaign_id", "lead_id"]).returning(CampaignLead.id))).scalar_one_or_none()
        await db.commit()
        if claim_id is None: continue
        if attempted: await pause_between_emails()
        attempted = True
        try:
            email_content = await generator.generate_personalized_email(lead, campaign)
            await SenderService.send_email(lead=lead, campaign_id=campaign.id, subject=email_content["subject"], body_html=email_content["body_html"], body_text=email_content["body_text"], db=db)
        except (smtplib.SMTPRecipientsRefused, SentNotRecorded, SuppressedLeadError) as e:
            # Bounced, opted out, or sent but not saved. The claim stays so this lead is not tried again.
            failed += 1; logger.warning("Campaign email failed: %s", e); continue
        except Exception as e:
            stop = isinstance(e, (DailyCapReached, SenderIdentityError))
            if not stop: failed += 1
            logger.warning("Campaign email not sent: %s", e)
            # Nothing reached the recipient, so give the lead back for a later run.
            try: await db.execute(delete(CampaignLead).where(CampaignLead.id == claim_id)); await db.commit()
            except Exception: await db.rollback(); break
            if stop: break
            continue
        now = datetime.now(timezone.utc)
        # The first follow-up waits for its own delay. With no steps there is nothing to follow up.
        await db.execute(update(CampaignLead).where(CampaignLead.id == claim_id).values(last_contacted_at=now,
            next_contact_at=now + timedelta(days=steps[0].get("delay_days", 3)) if steps else None, active=bool(steps)))
        await db.commit(); sent += 1
    return {"sent": sent, "failed": failed}
