import uuid
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.review_queue import ReviewQueue
from app.models.lead import Lead
from app.services.sender_service import SenderService

class ReviewNotFound(Exception): pass

class ReviewQueueService:
    @staticmethod
    async def add_to_review(lead, campaign_id, subject, body_html, body_text, db):
        review = ReviewQueue(lead_id=lead.id, campaign_id=campaign_id, subject=subject, body_html=body_html, body_text=body_text, status="pending")
        db.add(review); await db.commit(); return review

    @staticmethod
    async def approve(review_id: uuid.UUID, db: AsyncSession) -> dict:
        review = await db.get(ReviewQueue, review_id)
        if not review: raise ReviewNotFound()
        if review.status in ("approved", "rejected"): raise ValueError(f"Review is already {review.status}")
        lead = await db.get(Lead, review.lead_id)
        if not lead: raise ReviewNotFound()
        subject = review.edited_subject or review.subject; body_html = review.edited_body or review.body_html
        await SenderService.send_email(lead=lead, campaign_id=review.campaign_id, subject=subject, body_html=body_html, body_text=review.body_text, db=db)
        # Marked approved only after the send worked, so a failed send can be retried.
        review.status = "approved"; review.reviewed_at = datetime.now(timezone.utc)
        await db.commit(); return {"status":"sent"}

    @staticmethod
    async def reject(review_id: uuid.UUID, notes: str, db: AsyncSession) -> dict:
        review = await db.get(ReviewQueue, review_id)
        if not review: raise ReviewNotFound()
        review.status = "rejected"; review.reviewer_notes = notes; review.reviewed_at = datetime.now(timezone.utc)
        await db.commit(); return {"status":"rejected"}

    @staticmethod
    async def edit_and_approve(review_id: uuid.UUID, edited_subject: str, edited_body: str, db: AsyncSession) -> dict:
        review = await db.get(ReviewQueue, review_id)
        if not review: raise ReviewNotFound()
        review.edited_subject = edited_subject; review.edited_body = edited_body; review.status = "edited"; review.reviewed_at = datetime.now(timezone.utc)
        await db.commit(); return await ReviewQueueService.approve(review_id, db)

    @staticmethod
    async def get_pending_reviews(db: AsyncSession):
        result = await db.execute(select(ReviewQueue).where(ReviewQueue.status == "pending").order_by(ReviewQueue.created_at))
        return result.scalars().all()
