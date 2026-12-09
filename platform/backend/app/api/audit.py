import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.middleware.auth import workspace_id
from app.schemas.lead import AuditEventResponse
from app.services.audit import AuditService, sends_after_opt_out

router = APIRouter()

@router.get("/", response_model=list[AuditEventResponse])
async def list_events(email: str | None = None, limit: int = Query(200, ge=1, le=1000), ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """The newest events first. Give an address to see one person's record."""
    return list(reversed(await AuditService.events(db, ws, email)))[:limit]

@router.get("/verify")
async def verify(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Check the hash chain, and that no email went to an address after it opted out."""
    events = await AuditService.events(db, ws)
    return {**AuditService.verify_chain(events), "sends_after_opt_out": sends_after_opt_out(events)}

@router.get("/export")
async def export(format: str = Query("csv", pattern="^(csv|pdf)$"), email: str | None = None,
                 ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """The record as CSV or PDF, for the whole workspace or one address. The chain is always checked over the whole
    workspace, because one person's rows alone cannot show that nothing was removed between them."""
    events = await AuditService.events(db, ws); check = AuditService.verify_chain(events)
    if email: events = [e for e in events if e.email == email.strip().lower()]
    if email and not events: raise HTTPException(status_code=404, detail="No events for that address")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"); name = f"audit-{stamp}.{format}"
    headers = {"Content-Disposition": f'attachment; filename="{name}"', "X-Chain-Ok": str(check["ok"]).lower()}
    if format == "csv": return Response(AuditService.to_csv(events), media_type="text/csv; charset=utf-8", headers=headers)
    title = f"Consent and contact record: {email.strip().lower()}" if email else "Consent and contact record"
    return Response(AuditService.to_pdf(events, title, check), media_type="application/pdf", headers=headers)
