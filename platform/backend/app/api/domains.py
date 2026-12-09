import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.database import get_db
from app.middleware.auth import workspace_id
from app.models.deliverability import SendingDomain
from app.services.deliverability_service import DeliverabilityService, DmarcError, MAX_REPORT_BYTES
from app.services.dns_automation import DNSAutomation, DomainError, PROVIDERS

router = APIRouter()

class DomainIn(BaseModel):
    domain: str = Field(min_length=3, max_length=255)
    # The domain your company normally uses. The sending domain must be a different one.
    primary_domain: str = Field(min_length=3, max_length=255)
    provider: str = "google"
    dkim_selector: str | None = Field(default=None, max_length=63)
    dkim_value: str | None = Field(default=None, max_length=2000)
    spf_include: str | None = Field(default=None, max_length=255)
    # Where DMARC reports should go. Defaults to dmarc@ the sending domain.
    dmarc_rua: EmailStr | None = None

class DomainPatch(BaseModel):
    dkim_selector: str | None = Field(default=None, max_length=63)
    dkim_value: str | None = Field(default=None, max_length=2000)
    spf_include: str | None = Field(default=None, max_length=255)
    dmarc_rua: EmailStr | None = None

def view(d: SendingDomain, warnings: list[str] | None = None) -> dict:
    return {"id": str(d.id), "domain": d.domain, "primary_domain": d.primary_domain, "provider": d.provider, "provider_label": PROVIDERS[d.provider]["label"],
            "dkim_selector": d.dkim_selector, "dmarc_rua": d.dmarc_rua, "records": DNSAutomation.records(d), "last_check": d.last_check,
            "checked_at": d.checked_at.isoformat() if d.checked_at else None, "warnings": warnings or [], "cloudflare_configured": bool(settings.cloudflare_api_token)}

async def own_domain(domain_id: uuid.UUID, ws: uuid.UUID, db: AsyncSession) -> SendingDomain:
    d = await db.get(SendingDomain, domain_id)
    if not d or d.workspace_id != ws: raise HTTPException(status_code=404, detail="Domain not found")
    return d

@router.get("/providers")
async def providers():
    return [{"id": k, "label": v["label"], "dkim_selector": v["dkim_selector"], "dkim_help": v["dkim_help"]} for k, v in PROVIDERS.items()]

@router.get("/suggest")
async def suggest(primary_domain: str):
    try: return {"suggestions": DNSAutomation.suggest(DNSAutomation.clean(primary_domain)), "note": "Ideas only. Check at your registrar that the name is free."}
    except DomainError as e: raise HTTPException(status_code=400, detail=str(e))

@router.get("/")
async def list_domains(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(SendingDomain).where(SendingDomain.workspace_id == ws).order_by(SendingDomain.created_at))).scalars().all()
    return [view(d) for d in rows]

@router.post("/")
async def add_domain(data: DomainIn, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    try: ok = DNSAutomation.validate(data.domain, data.primary_domain, data.provider, data.dkim_selector)
    except DomainError as e: raise HTTPException(status_code=400, detail=str(e))
    d = SendingDomain(workspace_id=ws, domain=ok["domain"], primary_domain=ok["primary_domain"], provider=ok["provider"], dkim_selector=ok["dkim_selector"],
        dkim_value=(data.dkim_value or "").strip() or None, spf_include=(data.spf_include or "").strip() or None, dmarc_rua=str(data.dmarc_rua or f"dmarc@{ok['domain']}").lower())
    db.add(d)
    try: await db.commit()
    except IntegrityError: await db.rollback(); raise HTTPException(status_code=409, detail=f"{ok['domain']} is already set up")
    return view(d, ok["warnings"])

@router.patch("/{domain_id}")
async def update_domain(domain_id: uuid.UUID, data: DomainPatch, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    d = await own_domain(domain_id, ws, db)
    if data.dkim_selector is not None:
        try: d.dkim_selector = DNSAutomation.validate(d.domain, d.primary_domain, d.provider, data.dkim_selector)["dkim_selector"]
        except DomainError as e: raise HTTPException(status_code=400, detail=str(e))
    if data.dkim_value is not None: d.dkim_value = data.dkim_value.strip() or None
    if data.spf_include is not None: d.spf_include = data.spf_include.strip() or None
    if data.dmarc_rua is not None: d.dmarc_rua = str(data.dmarc_rua).lower()
    await db.commit(); return view(d)

@router.post("/{domain_id}/check")
async def check_domain(domain_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Look the domain up in DNS now and return a checklist: ok, warn or fail per record."""
    d = await own_domain(domain_id, ws, db)
    d.last_check = await DNSAutomation.verify(d); d.checked_at = datetime.now(timezone.utc)
    await db.commit(); return view(d)

@router.post("/{domain_id}/cloudflare")
async def cloudflare(domain_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Create the missing DNS records in Cloudflare. Existing records are never overwritten."""
    d = await own_domain(domain_id, ws, db)
    try: return await DNSAutomation.apply_cloudflare(d)
    except DomainError as e: raise HTTPException(status_code=400, detail=str(e))

@router.delete("/{domain_id}")
async def delete_domain(domain_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    d = await own_domain(domain_id, ws, db)
    await db.delete(d); await db.commit(); return {"deleted": str(domain_id)}

@router.get("/dmarc/summary")
async def dmarc_summary(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    return await DeliverabilityService.dmarc_summary(ws, db)

@router.post("/dmarc/upload")
async def dmarc_upload(file: UploadFile = File(...), ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Add one DMARC aggregate report (the .xml, .gz or .zip file a mail provider sends to the rua address)."""
    data = await file.read(MAX_REPORT_BYTES + 1)
    try: report = DeliverabilityService.parse_dmarc(data)
    except DmarcError as e: raise HTTPException(status_code=400, detail=str(e))
    new = await DeliverabilityService.store_dmarc(report, ws, db)
    return {"stored": new, "domain": report["domain"], "org_name": report["org_name"], "report_id": report["report_id"], "messages": report["total"], "passed": report["passed"], "failed": report["failed"]}
