import uuid
from datetime import timezone
from fastapi import APIRouter, UploadFile, File, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.middleware.auth import workspace_id
from sqlalchemy import select
from app.services import jurisdiction
from app.services.audit import AuditService
from app.services.lead_service import LeadService, LeadImportError, parse_country
from app.schemas.lead import LeadResponse, LeadComplianceUpdate, EvidenceCreate, EvidenceResponse
from app.models.lead import Lead
from app.services.research_service import ResearchService

router = APIRouter()

@router.post("/upload-csv")
async def upload_csv(file: UploadFile = File(...), ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    content = await file.read()
    try: result = await LeadService.import_csv(content, ws, db, file_name=(file.filename or "")[:200] or None)
    except LeadImportError as e: raise HTTPException(status_code=400, detail=str(e))
    leads = result["leads"]
    message = (f"Imported {len(leads)} leads, skipped {result['skipped']} blank or duplicate rows and {result['suppressed']} suppressed addresses. "
               f"{result['refused']} of the imported leads cannot be emailed under their country's rules yet.")
    return {"message": message, "imported": len(leads), "skipped": result["skipped"], "suppressed": result["suppressed"], "refused": result["refused"],
            "lead_ids": [str(l.id) for l in leads]}

@router.get("/", response_model=list[LeadResponse])
async def list_leads(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    return await LeadService.get_all_leads(ws, db)

@router.get("/rules")
async def country_rules():
    """The countries with a rule set, the law each follows and its source. Not legal advice."""
    from app.config import settings
    return {"rules": [{"country": r.country, "law": r.law, "basis": r.basis, "opt_out_days": r.opt_out_days, "say_solicitation": r.say_solicitation,
                       "source": r.source, "checked_against_primary_source": r.primary} for r in jurisdiction.RULES.values()],
            "default_country": settings.default_country.strip().upper() or None, "unlisted_country_rule": settings.unlisted_country_rule}

@router.post("/recheck-compliance")
async def recheck_compliance(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Decide again for every lead, after DEFAULT_COUNTRY or UNLISTED_COUNTRY_RULE changed."""
    leads = (await db.execute(select(Lead).where(Lead.workspace_id == ws))).scalars().all(); changed = 0
    for lead in leads:
        before = (lead.country, lead.legal_basis, lead.send_block); v = jurisdiction.apply(lead)
        if before != (lead.country, lead.legal_basis, lead.send_block):
            changed += 1
            await AuditService.record(db, ws, "compliance_rechecked", lead=lead, country=v.country, country_from=v.country_from, basis=v.basis, refused=v.reason)
    await db.commit()
    return {"leads": len(leads), "changed": changed, "refused": sum(1 for l in leads if l.send_block)}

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

@router.patch("/{lead_id}/compliance", response_model=LeadResponse)
async def update_compliance(lead_id: uuid.UUID, data: LeadComplianceUpdate, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Record the lead's country, subscriber type, where their address is published, or their consent. The verdict is
    worked out again and every change goes into the audit record."""
    lead = await own_lead(lead_id, ws, db); given = data.model_dump(exclude_unset=True)
    if "country" in given:
        if given["country"] and not parse_country(given["country"]): raise HTTPException(status_code=422, detail="country must be a two-letter code such as GB")
        lead.country = parse_country(given["country"]); lead.country_from = "import" if lead.country else None
    if "subscriber_type" in given: lead.subscriber_type = given["subscriber_type"] or None
    if "address_source" in given: lead.address_source = (given["address_source"] or "").strip() or None
    if "consent_source" in given and not (given["consent_source"] or "").strip():
        lead.consent_at = lead.consent_source = None
    elif "consent_at" in given or "consent_source" in given:
        at = given.get("consent_at", lead.consent_at); where = (given.get("consent_source") or lead.consent_source or "").strip()
        if not at or not where: raise HTTPException(status_code=422, detail="Consent needs both consent_at and consent_source")
        if at.tzinfo is None: at = at.replace(tzinfo=timezone.utc)
        lead.consent_at = at; lead.consent_source = where
        await AuditService.record(db, ws, "consent_recorded", lead=lead, consent_at=at, consent_source=where)
    v = jurisdiction.apply(lead)
    await AuditService.record(db, ws, "compliance_updated", lead=lead, changed=sorted(given), country=v.country, country_from=v.country_from,
                              subscriber_type=lead.subscriber_type, address_source=lead.address_source, basis=v.basis, refused=v.reason)
    await db.commit(); await db.refresh(lead); return lead
