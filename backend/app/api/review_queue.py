from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.middleware.auth import workspace_id
from app.services.review_queue_service import ReviewQueueService, ReviewNotFound
from app.services.sender_service import SuppressedLeadError, DailyCapReached
from app.services.compliance_service import SenderIdentityError
import uuid

router = APIRouter()

async def _run(coro):
    try: return await coro
    except ReviewNotFound: raise HTTPException(status_code=404, detail="Review not found")
    except DailyCapReached as e: raise HTTPException(status_code=429, detail=str(e))
    except (SuppressedLeadError, SenderIdentityError, ValueError) as e: raise HTTPException(status_code=400, detail=str(e))
    except HTTPException: raise
    except Exception as e: raise HTTPException(status_code=502, detail=f"Email was not sent: {type(e).__name__}")

@router.get("/pending")
async def get_pending(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    reviews = await ReviewQueueService.get_pending_reviews(ws, db)
    return [{"id":str(r.id),"lead_id":str(r.lead_id),"subject":r.subject,"body_text":r.body_text,"status":r.status,"kind":r.kind or "email","in_reply_to":r.in_reply_to} for r in reviews]

@router.post("/{review_id}/approve")
async def approve_review(review_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)): return await _run(ReviewQueueService.approve(review_id, ws, db))

@router.post("/{review_id}/reject")
async def reject_review(review_id: uuid.UUID, notes: str = "", ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)): return await _run(ReviewQueueService.reject(review_id, ws, notes, db))

@router.post("/{review_id}/edit")
async def edit_review(review_id: uuid.UUID, edited_subject: str, edited_body: str, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)): return await _run(ReviewQueueService.edit_and_approve(review_id, ws, edited_subject, edited_body, db))
