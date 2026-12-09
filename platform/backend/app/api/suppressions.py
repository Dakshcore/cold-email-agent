import uuid
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.middleware.auth import workspace_id
from app.schemas.lead import SuppressionCreate, SuppressionResponse
from app.services.suppression import SuppressionService

router = APIRouter()

@router.get("/", response_model=list[SuppressionResponse])
async def list_suppressions(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """This workspace's entries. Opt-outs and bounces recorded in other workspaces also apply but are not listed."""
    return await SuppressionService.list(db, ws)

@router.get("/check")
async def check(address: str, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Would an email to this address be stopped, and by which entry?"""
    entry = await SuppressionService.blocked(address, ws, db)
    return {"address": address.strip().lower(), "suppressed": bool(entry),
            "by": {"value": entry.value, "kind": entry.kind, "reason": entry.reason} if entry else None}

@router.post("/", response_model=SuppressionResponse)
async def add_suppression(data: SuppressionCreate, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Add an address or a domain. It applies to this workspace only."""
    try: row = await SuppressionService.add(db, ws, data.value, "manual", note=data.note)
    except ValueError as e: raise HTTPException(status_code=422, detail=str(e))
    await db.commit(); await db.refresh(row); return row

@router.delete("/{suppression_id}")
async def remove_suppression(suppression_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Remove an entry you added. Opt-outs and bounces cannot be removed."""
    try: await SuppressionService.remove(db, ws, suppression_id)
    except LookupError as e: raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e: raise HTTPException(status_code=409, detail=str(e))
    return {"removed": True}
