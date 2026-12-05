import re, smtplib, uuid
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from app.models.review_queue import ReviewQueue
from app.models.lead import Lead
from app.models.email_log import EmailLog
from app.models.campaign_lead import CampaignLead
from app.services.audit import AuditService
from app.services.sender_service import SenderService, SentNotRecorded

class ReviewNotFound(Exception): pass

OPEN = ("pending", "edited")

class ReviewQueueService:
    @staticmethod
    async def _own(review_id: uuid.UUID, workspace_id: uuid.UUID, db: AsyncSession):
        """The review and its lead, if the lead belongs to the caller's workspace."""
        review = await db.get(ReviewQueue, review_id)
        lead = await db.get(Lead, review.lead_id) if review else None
        if not review or not lead or lead.workspace_id != workspace_id: raise ReviewNotFound()
        return review, lead

    @staticmethod
    async def _set(review_id: uuid.UUID, db: AsyncSession, only_if: str | None = None, **values) -> int:
        stmt = update(ReviewQueue).where(ReviewQueue.id == review_id).values(**values).execution_options(synchronize_session=False)
        if only_if: stmt = stmt.where(ReviewQueue.status == only_if)
        changed = (await db.execute(stmt)).rowcount
        await db.commit(); return changed

    @staticmethod
    async def approve(review_id: uuid.UUID, workspace_id: uuid.UUID, db: AsyncSession) -> dict:
        review, lead = await ReviewQueueService._own(review_id, workspace_id, db)
        await db.refresh(review); previous = review.status
        if previous not in OPEN: raise ValueError(f"Review is already {previous}")
        if review.kind == "email" and review.step is not None: return await ReviewQueueService._release(review, lead, previous, db)
        subject = review.edited_subject or review.subject; body_html = review.edited_body or review.body_html
        # Claim the review before sending. Two clicks on Approve cannot both get past this line.
        # If the server dies mid-send the review stays "sending" and is not sent again.
        if not await ReviewQueueService._set(review_id, db, only_if=previous, status="sending"): raise ValueError("Review is already being sent")
        try:
            prefer = (await db.execute(select(EmailLog.sent_from).where(EmailLog.lead_id == lead.id, EmailLog.message_id.isnot(None)).order_by(EmailLog.sent_at.desc()).limit(1))).scalar_one_or_none()
            # An edited body is HTML typed by the user; the plain-text part follows it.
            body_text = review.body_text if not review.edited_body else re.sub(r"<[^>]+>", "", review.edited_body)
            await SenderService.send_email(lead=lead, campaign_id=review.campaign_id, subject=subject, body_html=body_html, body_text=body_text, db=db,
                in_reply_to=review.in_reply_to, prefer_sender=prefer, log_fields={"step_type": "reply" if review.kind != "email" else None},
                first_contact=review.kind == "email")
        except SentNotRecorded: raise
        except smtplib.SMTPRecipientsRefused:
            await ReviewQueueService._set(review_id, db, status="rejected", reviewer_notes="The mail server refused this address", reviewed_at=datetime.now(timezone.utc)); raise
        except Exception:
            # Nothing was sent, so the review can be approved again later.
            await db.rollback(); await ReviewQueueService._set(review_id, db, status=previous); raise
        await ReviewQueueService._set(review_id, db, status="approved", reviewed_at=datetime.now(timezone.utc))
        return {"status":"sent"}

    @staticmethod
    async def _release(review: ReviewQueue, lead: Lead, previous: str, db: AsyncSession) -> dict:
        """Approve a campaign email. It is not sent from here: its step becomes due again and the sequence run sends
        it as approved, inside the lead's hours, under the daily cap and the per-company limit, in the right thread."""
        now = datetime.now(timezone.utc)
        if not await ReviewQueueService._set(review.id, db, only_if=previous, status="approved", reviewed_at=now): raise ValueError("Review is already being handled")
        due = (await db.execute(update(CampaignLead).where(CampaignLead.campaign_id == review.campaign_id, CampaignLead.lead_id == lead.id,
            CampaignLead.current_step == review.step, CampaignLead.active == False).values(active=True, next_contact_at=now)
            .execution_options(synchronize_session=False))).rowcount
        if not due:
            # The lead left the sequence meanwhile (replied, opted out, campaign moved on). Nothing will send it.
            await db.rollback(); await ReviewQueueService._set(review.id, db, status=previous)
            raise ValueError("This email can no longer be sent: the lead is not waiting at this step any more")
        await AuditService.record(db, lead.workspace_id, "review_approved", lead=lead, review_id=str(review.id), campaign_id=str(review.campaign_id),
                                  step=review.step, edited=bool(review.edited_body or review.edited_subject))
        await db.commit()
        return {"status": "approved", "sends": "at the next sequence run inside the lead's hours"}

    @staticmethod
    async def reject(review_id: uuid.UUID, workspace_id: uuid.UUID, notes: str, db: AsyncSession) -> dict:
        review, lead = await ReviewQueueService._own(review_id, workspace_id, db)
        await db.refresh(review)
        if review.status not in OPEN: raise ValueError(f"Review is already {review.status}")
        if not await ReviewQueueService._set(review_id, db, only_if=review.status, status="rejected", reviewer_notes=notes, reviewed_at=datetime.now(timezone.utc)):
            raise ValueError("Review is already being handled")
        # A rejected campaign email ends this lead's sequence in this campaign: its step stays inactive.
        await AuditService.record(db, lead.workspace_id, "review_rejected", lead=lead, review_id=str(review_id), campaign_id=str(review.campaign_id),
                                  step=review.step, kind=review.kind, notes=notes[:500])
        await db.commit()
        return {"status":"rejected"}

    @staticmethod
    async def edit_and_approve(review_id: uuid.UUID, workspace_id: uuid.UUID, edited_subject: str, edited_body: str, db: AsyncSession) -> dict:
        review, _ = await ReviewQueueService._own(review_id, workspace_id, db)
        await db.refresh(review)
        if review.status not in OPEN: raise ValueError(f"Review is already {review.status}")
        await ReviewQueueService._set(review_id, db, edited_subject=edited_subject, edited_body=edited_body, status="edited", reviewed_at=datetime.now(timezone.utc))
        return await ReviewQueueService.approve(review_id, workspace_id, db)

    @staticmethod
    async def get_pending_reviews(workspace_id: uuid.UUID, db: AsyncSession):
        """Reviews waiting for a person, oldest first, with the lead's address."""
        result = await db.execute(select(ReviewQueue, Lead.email).join(Lead, Lead.id == ReviewQueue.lead_id)
            .where(Lead.workspace_id == workspace_id, ReviewQueue.status.in_(OPEN)).order_by(ReviewQueue.created_at))
        return result.all()
