import uuid
from fastapi import APIRouter, UploadFile, File, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.middleware.auth import workspace_id
from app.services.lead_service import LeadService, LeadImportError
from app.schemas.lead import LeadResponse

router = APIRouter()

@router.post("/upload-csv")
async def upload_csv(file: UploadFile = File(...), ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    content = await file.read()
    try: result = await LeadService.import_csv(content, ws, db)
    except LeadImportError as e: raise HTTPException(status_code=400, detail=str(e))
    leads = result["leads"]
    return {"message":f"Imported {len(leads)} leads, skipped {result['skipped']} blank or duplicate rows","imported":len(leads),"skipped":result["skipped"],"lead_ids":[str(l.id) for l in leads]}

@router.get("/", response_model=list[LeadResponse])
async def list_leads(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    return await LeadService.get_all_leads(ws, db)
