from fastapi import APIRouter, UploadFile, File, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.lead_service import LeadService
from app.schemas.lead import LeadResponse

router = APIRouter()

@router.post("/upload-csv")
async def upload_csv(file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    content = await file.read()
    leads = await LeadService.import_csv(content, db)
    return {"message":f"Imported {len(leads)} leads","lead_ids":[str(l.id) for l in leads]}

@router.get("/", response_model=list[LeadResponse])
async def list_leads(db: AsyncSession = Depends(get_db)):
    return await LeadService.get_all_leads(db)
