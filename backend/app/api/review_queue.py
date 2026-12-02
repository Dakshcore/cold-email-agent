from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.review_queue_service import ReviewQueueService, ReviewNotFound
from app.services.sender_service import SuppressedLeadError
from app.services.compliance_service import SenderIdentityError
import uuid

router = APIRouter()

async def _run(coro):
    try: return await coro
    except ReviewNotFound: raise HTTPException(status_code=404, detail="Review not found")
    except (SuppressedLeadError, SenderIdentityError, ValueError) as e: raise HTTPException(status_code=400, detail=str(e))
    except HTTPException: raise
    except Exception as e: raise HTTPException(status_code=502, detail=f"Email was not sent: {type(e).__name__}")

@router.get("/pending")
async def get_pending(db: AsyncSession = Depends(get_db)):
    reviews = await ReviewQueueService.get_pending_reviews(db)
    return [{"id":str(r.id),"lead_id":str(r.lead_id),"subject":r.subject,"body_text":r.body_text,"status":r.status} for r in reviews]

@router.post("/{review_id}/approve")
async def approve_review(review_id: uuid.UUID, db: AsyncSession = Depends(get_db)): return await _run(ReviewQueueService.approve(review_id, db))

@router.post("/{review_id}/reject")
async def reject_review(review_id: uuid.UUID, notes: str = "", db: AsyncSession = Depends(get_db)): return await _run(ReviewQueueService.reject(review_id, notes, db))

@router.post("/{review_id}/edit")
async def edit_review(review_id: uuid.UUID, edited_subject: str, edited_body: str, db: AsyncSession = Depends(get_db)): return await _run(ReviewQueueService.edit_and_approve(review_id, edited_subject, edited_body, db))
