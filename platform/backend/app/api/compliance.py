import uuid
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.models.lead import Lead
from app.services.compliance_service import ComplianceService

router = APIRouter()

def _page(body: str) -> str:
    return f"<!doctype html><html><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><title>Unsubscribe</title></head><body style=\"font-family:sans-serif;max-width:480px;margin:60px auto;padding:0 16px;\">{body}</body></html>"

# The link in the email opens a confirm page. Only the POST changes anything, so mail
# scanners that pre-open links cannot unsubscribe someone by accident.
@router.get("/unsubscribe/{lead_id}", response_class=HTMLResponse)
async def unsubscribe_page(lead_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    if not await db.get(Lead, lead_id): raise HTTPException(status_code=404, detail="Unknown unsubscribe link")
    return _page(f"<h2>Unsubscribe</h2><p>Confirm that you do not want any more emails from us.</p><form method=\"post\" action=\"/api/compliance/unsubscribe/{lead_id}\"><button type=\"submit\" style=\"padding:10px 18px;\">Unsubscribe</button></form>")

# Also the target of the List-Unsubscribe-Post header (one-click unsubscribe, RFC 8058).
@router.post("/unsubscribe/{lead_id}", response_class=HTMLResponse)
async def unsubscribe(lead_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    if not await ComplianceService.unsubscribe(lead_id, db): raise HTTPException(status_code=404, detail="Unknown unsubscribe link")
    return _page("<h2>You are unsubscribed</h2><p>You will not receive any more emails from us.</p>")
