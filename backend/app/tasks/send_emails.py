import logging, smtplib, uuid
from datetime import datetime, timedelta, timezone
from sqlalchemy import delete, update
from sqlalchemy.dialects.postgresql import insert
from app.tasks.celery_app import celery_app
from app.database import async_session, run_task
from app.services.lead_service import LeadService
from app.services.email_generator import EmailGenerator
from app.services.sender_service import SenderService, DailyCapReached, RefusedByLaw, SentNotRecorded, SuppressedLeadError
from app.services.compliance_service import SenderIdentityError
from app.services.sequence_service import pause_between_emails, send_step
from app.services.pacing import PacingService, NotNow
from app.services.review_policy import QueuedForReview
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
            logger.info("send_campaign_emails: campaign %s is already being sent", cid); return {"sent": 0, "failed": 0, "scheduled": 0, "skipped": "already running"}
    return run_task(_run)

async def _send(cid, lock, db):
    campaign = await db.get(Campaign, cid)
    if not campaign: logger.warning("send_campaign_emails: campaign %s not found", cid); return {"sent": 0, "failed": 0, "scheduled": 0}
    # Leads of this workspace that the campaign has not emailed yet. There is no per-campaign
    # lead list: a send goes to every sendable lead, 50 at a time.
    leads = await LeadService.get_sendable_leads(db, campaign, limit=50)
    steps = campaign.sequence_steps or []
    generator = EmailGenerator(); sent = failed = scheduled = refused = queued = 0; attempted = False
    def row(claim_id): return update(CampaignLead).where(CampaignLead.id == claim_id).execution_options(synchronize_session=False)
    for lead in leads:
        if not still_held(lock): logger.warning("send_campaign_emails: lost the lock on campaign %s, stopping", cid); break
        # Claim the lead before anything is sent. The unique (campaign, lead) row is what stops
        # a second email: if a worker dies mid-send the claim stays and the lead is not emailed again.
        claim_id = (await db.execute(insert(CampaignLead).values(id=uuid.uuid4(), campaign_id=campaign.id, lead_id=lead.id, current_step=1, active=False)
            .on_conflict_do_nothing(index_elements=["campaign_id", "lead_id"]).returning(CampaignLead.id))).scalar_one_or_none()
        await db.commit()
        if claim_id is None: continue
        # Outside the lead's hours, the claim becomes a first email waiting for their next window.
        # The hourly sequence run sends it then.
        wait = PacingService.next_window(lead, campaign)
        if wait:
            await db.execute(row(claim_id).values(current_step=0, active=True, next_contact_at=wait)); await db.commit(); scheduled += 1; continue
        if attempted: await pause_between_emails()
        attempted = True
        try:
            await send_step(generator, lead, campaign, 0, db)
        except QueuedForReview as e:
            # Written and put in the review queue. The claim stays, inactive, until a person approves the
            # email (the sequence run then sends it inside the lead's hours) or rejects it.
            logger.info("First email to lead %s waits for review: %s", lead.id, e.reason)
            await db.execute(row(claim_id).values(current_step=0, active=False, next_contact_at=None)); await db.commit(); queued += 1; continue
        except NotNow as e:
            # The lead's company has had its emails for the week. Same as above: wait, then send.
            logger.info("First email to lead %s waits: %s", lead.id, e.reason)
            await db.execute(row(claim_id).values(current_step=0, active=True, next_contact_at=e.retry_at)); await db.commit(); scheduled += 1; continue
        except RefusedByLaw as e:
            # Nothing was sent and the verdict is saved on the lead, so later runs skip it. Give the claim
            # back: once the lead's country or consent is recorded, a later run can send to it.
            refused += 1; logger.info("Campaign email to lead %s refused: %s", lead.id, e)
            try: await db.execute(delete(CampaignLead).where(CampaignLead.id == claim_id)); await db.commit()
            except Exception: await db.rollback(); break
            continue
        except (smtplib.SMTPRecipientsRefused, SentNotRecorded, SuppressedLeadError) as e:
            # Hard bounce, opted out, or sent but not saved. The claim stays so this lead is not tried again.
            failed += 1; logger.warning("Campaign email failed: %s", e); continue
        except Exception as e:
            stop = isinstance(e, (DailyCapReached, SenderIdentityError))
            if not stop: failed += 1
            logger.warning("Campaign email not sent: %s", e)
            # Nothing reached the recipient, so give the lead back for a later run. That covers a soft
            # bounce too: the lead is tried again until the third one suppresses it.
            try: await db.execute(delete(CampaignLead).where(CampaignLead.id == claim_id)); await db.commit()
            except Exception: await db.rollback(); break
            if stop: break
            continue
        now = datetime.now(timezone.utc)
        # The first follow-up waits for its own delay. With no steps there is nothing to follow up.
        await db.execute(row(claim_id).values(last_contacted_at=now,
            next_contact_at=now + timedelta(days=steps[0].get("delay_days", 3)) if steps else None, active=bool(steps)))
        await db.commit(); sent += 1
    return {"sent": sent, "failed": failed, "scheduled": scheduled, "refused": refused, "queued": queued}
