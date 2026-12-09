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
    rows = await ReviewQueueService.get_pending_reviews(ws, db)
    return [{"id":str(r.id),"lead_id":str(r.lead_id),"lead_email":email,"campaign_id":str(r.campaign_id),"subject":r.subject,"body_text":r.body_text,
             "body_html":r.body_html,"status":r.status,"kind":r.kind or "email","step":r.step,"sender":r.sender,"held_because":r.held_because,
             "in_reply_to":r.in_reply_to,"created_at":r.created_at.isoformat() if r.created_at else None} for r, email in rows]

def _kick_sequences(result: dict) -> dict:
    """An approved campaign email goes out at the next sequence run. Start one now rather than at the top of the hour."""
    if result.get("status") == "approved":
        try:
            from app.tasks.process_sequences import process_sequences_task
            process_sequences_task.delay()
        except Exception: pass  # The hourly run sends it.
    return result

@router.post("/{review_id}/approve")
async def approve_review(review_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    return _kick_sequences(await _run(ReviewQueueService.approve(review_id, ws, db)))

@router.post("/{review_id}/reject")
async def reject_review(review_id: uuid.UUID, notes: str = "", ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)): return await _run(ReviewQueueService.reject(review_id, ws, notes, db))

@router.post("/{review_id}/edit")
async def edit_review(review_id: uuid.UUID, edited_subject: str, edited_body: str, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    return _kick_sequences(await _run(ReviewQueueService.edit_and_approve(review_id, ws, edited_subject, edited_body, db)))
