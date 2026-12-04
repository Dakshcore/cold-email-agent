import uuid
from fastapi import APIRouter, UploadFile, File, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.middleware.auth import workspace_id
from app.services.lead_service import LeadService, LeadImportError
from app.schemas.lead import LeadResponse, EvidenceCreate, EvidenceResponse
from app.models.lead import Lead
from app.services.research_service import ResearchService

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

async def own_lead(lead_id: uuid.UUID, ws: uuid.UUID, db: AsyncSession) -> Lead:
    lead = await db.get(Lead, lead_id)
    if not lead or lead.workspace_id != ws: raise HTTPException(status_code=404, detail="Lead not found")
    return lead

@router.get("/{lead_id}/evidence", response_model=list[EvidenceResponse])
async def list_evidence(lead_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """The lead's researched facts, in the order the email writer gets them."""
    await own_lead(lead_id, ws, db)
    return await ResearchService.evidence_for(lead_id, db)

@router.post("/{lead_id}/research", response_model=list[EvidenceResponse])
async def research_lead(lead_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Read the lead's company website and feed now. Returns the facts found this time."""
    return await ResearchService.research(await own_lead(lead_id, ws, db), db)

@router.post("/{lead_id}/evidence", response_model=EvidenceResponse)
async def add_evidence(lead_id: uuid.UUID, data: EvidenceCreate, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """A fact you found yourself, with where you found it."""
    return await ResearchService.add_manual(await own_lead(lead_id, ws, db), data.text, data.source_url, db)
