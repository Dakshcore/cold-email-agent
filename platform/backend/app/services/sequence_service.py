import asyncio, logging, random, re, smtplib, uuid
from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete
from app.config import settings
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead
from app.models.email_log import EmailLog
from app.models.ab_test import ABTestAssignment
from app.models.review_queue import ReviewQueue
from app.models.lead import Lead, LeadStatus
from app.services.email_generator import EmailGenerator
from app.services.sender_service import SenderService, DailyCapReached, RefusedByLaw, SentNotRecorded, SuppressedLeadError
from app.services.suppression import SuppressionService
from app.services.compliance_service import SenderIdentityError
from app.services.research_service import ResearchService
from app.services.ab_testing_service import ABTestingService
from app.services.pacing import PacingService, NotNow
from app.services.locks import still_held
from app.services import review_policy
from app.services.audit import AuditService

logger = logging.getLogger("cold_email_agent")

async def pause_between_emails():
    low = max(0, settings.min_delay_between_emails); high = max(low, settings.max_delay_between_emails)
    if high > 0: await asyncio.sleep(random.uniform(low, high))

async def first_email(lead_id, campaign_id, db: AsyncSession) -> EmailLog | None:
    """The first email this campaign delivered to this lead. Follow-ups are threaded under it."""
    return (await db.execute(select(EmailLog).where(EmailLog.lead_id == lead_id, EmailLog.campaign_id == campaign_id, EmailLog.message_id.isnot(None))
        .order_by(EmailLog.sent_at).limit(1))).scalars().first()

async def approved_review(lead_id, campaign_id, step_no: int, db: AsyncSession) -> ReviewQueue | None:
    """An approved email for this step that has not gone out yet."""
    return (await db.execute(select(ReviewQueue).where(ReviewQueue.lead_id == lead_id, ReviewQueue.campaign_id == campaign_id, ReviewQueue.kind == "email",
        ReviewQueue.step == step_no, ReviewQueue.status == "approved").order_by(ReviewQueue.reviewed_at.desc()).limit(1))).scalars().first()

def reviewed_content(review: ReviewQueue) -> dict:
    """The email as the reviewer approved it. An edited body is HTML typed by the reviewer; the plain-text part follows it."""
    content = dict(review.meta or {})
    content.update(subject=review.edited_subject or review.subject, body_html=review.edited_body or review.body_html,
                   body_text=review.body_text if not review.edited_body else re.sub(r"<[^>]+>", "", review.edited_body))
    return content

async def send_step(generator: EmailGenerator, lead: Lead, campaign: Campaign, step_no: int, db: AsyncSession) -> EmailLog:
    """Write and send email number `step_no` of the campaign to one lead: 0 is the first email, n is follow-up n.
    The writer gets the lead's researched facts and the step's job. The first email takes part in the campaign's
    A/B test. A follow-up goes in the same thread as the first email, from the same mailbox when it has room.
    Unless a person has approved it, the email goes to the review queue instead (raises QueuedForReview);
    see app/services/review_policy.py. An approved email is sent as approved, without being written again.
    Raises NotNow when the lead's company has had its emails for the week."""
    steps = campaign.sequence_steps or []
    step = steps[step_no - 1] if step_no else None
    review = await approved_review(lead.id, campaign.id, step_no, db)
    if review:
        content = reviewed_content(review); mode = None
        test_id, variant = content.get("test_id"), content.get("variant")
    else:
        # A lead sent to straight after import has not been looked up yet: do it now, once.
        if not step_no and not ResearchService.researched(lead): await ResearchService.research(lead, db)
        test, picked = await ABTestingService.variant_for(campaign.id, lead, db) if not step_no else (None, None)
        content = await generator.generate_personalized_email(lead, campaign, evidence=await ResearchService.evidence_for(lead.id, db), step=step, variant=picked)
        test_id, variant = (str(test.id), picked["variant"]) if test is not None else (None, None)
        mode = review_policy.UNLESS_TRUSTED if campaign.auto_send else review_policy.ALWAYS
    in_reply_to = prefer = None
    if step_no:
        first = await first_email(lead.id, campaign.id, db)
        if first:
            in_reply_to, prefer = first.message_id, first.sent_from
            # A follow-up reads as part of the same conversation unless the user wrote it its own subject.
            if not review and not step.get("subject_template"): content["subject"] = first.subject if first.subject.lower().startswith("re:") else f"Re: {first.subject}"
    try:
        log = await SenderService.send_email(lead=lead, campaign_id=campaign.id, subject=content["subject"], body_html=content["body_html"], body_text=content["body_text"],
            db=db, paced=True, in_reply_to=in_reply_to, prefer_sender=prefer, log_fields=content, review=mode)
    except review_policy.HeldForReview as held:
        # Nothing was sent or written to the send log. The review is saved in the same transaction.
        meta = {k: (str(content[k]) if k == "evidence_id" and content.get(k) is not None else content.get(k)) for k in ("evidence_id", "evidence_url", "claim_check", "step_type")}
        meta.update(test_id=test_id, variant=variant)
        queued = ReviewQueue(lead_id=lead.id, campaign_id=campaign.id, subject=content["subject"], body_html=content["body_html"], body_text=content["body_text"],
            status="pending", kind="email", step=step_no, sender=held.sender, held_because=held.reason[:255], meta=meta)
        db.add(queued); await db.flush()
        await AuditService.record(db, lead.workspace_id, "review_queued", lead=lead, campaign_id=str(campaign.id), step=step_no, review_id=str(queued.id), reason=held.reason)
        review_id = queued.id; await db.commit()
        raise review_policy.QueuedForReview(review_id, held.reason)
    if review:
        try: await db.execute(update(ReviewQueue).where(ReviewQueue.id == review.id).values(status="sent", email_log_id=log.id).execution_options(synchronize_session=False)); await db.commit()
        except Exception as e: await db.rollback(); logger.warning("Review %s sent but not marked: %s", review.id, type(e).__name__)
    if test_id:
        # The email went out; a lost assignment row only costs the test one data point.
        try: db.add(ABTestAssignment(test_id=uuid.UUID(str(test_id)), lead_id=lead.id, variant=variant, email_log_id=log.id)); await db.commit()
        except Exception as e: await db.rollback(); logger.warning("A/B assignment not saved: %s", type(e).__name__)
    return log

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
            if not SenderService.can_email(lead) or lead.status == LeadStatus.REPLIED or await SuppressionService.blocked(lead.email, lead.workspace_id, db):
                cl.active = False; await db.commit(); continue
            steps = campaign.sequence_steps or []
            if cl.current_step > len(steps): cl.active = False; await db.commit(); continue
            step_no = cl.current_step; due_at = cl.next_contact_at
            # Outside the lead's hours: wait for the next window without claiming anything.
            wait = PacingService.next_window(lead, campaign, now)
            if wait:
                await db.execute(row(cl.id).where(CampaignLead.current_step == step_no, CampaignLead.next_contact_at == due_at).values(next_contact_at=wait)); await db.commit(); continue
            # Claim this step before sending: clear the due time, and only if nobody else has.
            # Two runs cannot both win, and a worker that dies mid-send leaves the step not due.
            claimed = (await db.execute(row(cl.id).where(CampaignLead.active == True, CampaignLead.current_step == step_no,
                CampaignLead.next_contact_at <= now).values(next_contact_at=None))).rowcount
            await db.commit()
            if not claimed: continue
            if attempted: await pause_between_emails()
            attempted = True
            try:
                await send_step(generator, lead, campaign, step_no, db)
            except review_policy.QueuedForReview as e:
                # Written and waiting for a person. The step stays claimed and inactive until the review is
                # approved (it then becomes due again) or rejected (no more emails to this lead from this campaign).
                logger.info("Email to lead %s waits for review: %s", lead.id, e.reason)
                await db.execute(row(cl.id).values(active=False, next_contact_at=None)); await db.commit(); continue
            except NotNow as e:
                # The company has had its emails for the week. Nothing was sent; try when a slot frees up.
                logger.info("Email to lead %s waits: %s", lead.id, e.reason)
                await db.execute(row(cl.id).values(next_contact_at=e.retry_at)); await db.commit(); continue
            except (smtplib.SMTPRecipientsRefused, SentNotRecorded, SuppressedLeadError) as e:
                # Bounced, suppressed, refused under the lead's country rules, or sent but not saved: no more
                # emails for this lead. A first email that was refused gives its claim back, so the campaign can
                # send it once the lead's country or consent is recorded.
                logger.warning("Sequence email failed: %s", e)
                refused_first = isinstance(e, RefusedByLaw) and step_no == 0
                try: await db.execute(delete(CampaignLead).where(CampaignLead.id == cl.id) if refused_first else row(cl.id).values(active=False)); await db.commit()
                except Exception: await db.rollback(); break
                continue
            except Exception as e:
                logger.warning("Sequence email not sent: %s", e)
                # Nothing reached the recipient, so the step becomes due again.
                try: await db.execute(row(cl.id).values(next_contact_at=due_at)); await db.commit()
                except Exception: await db.rollback(); break
                if isinstance(e, (DailyCapReached, SenderIdentityError)): break
                continue
            sent_at = datetime.now(timezone.utc); more = step_no + 1 <= len(steps)
            await db.execute(row(cl.id).values(current_step=step_no + 1, last_contacted_at=sent_at, active=more,
                next_contact_at=sent_at + timedelta(days=steps[step_no].get("delay_days", 3)) if more else None))
            await db.commit()
