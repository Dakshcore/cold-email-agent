import csv, io
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.models.lead import Lead, LeadStatus
from app.models.campaign_lead import CampaignLead
from app.services.verification_service import VerificationService
from app.services.observability import LEADS_IMPORTED

class LeadImportError(ValueError):
    """The uploaded file cannot be read as a lead list."""

class LeadService:
    @staticmethod
    async def import_csv(file_content: bytes, db: AsyncSession) -> dict:
        try: text = file_content.decode("utf-8-sig")
        except UnicodeDecodeError: raise LeadImportError("File is not UTF-8 text")
        reader = csv.DictReader(io.StringIO(text))
        columns = {(c or "").strip().lower(): c for c in (reader.fieldnames or [])}
        if "email" not in columns: raise LeadImportError("CSV needs an 'email' column")
        def cell(row, name):
            value = row.get(columns.get(name, name)) or ""
            return value.strip() or None
        rows = []; seen = set(); skipped = 0
        for row in reader:
            address = cell(row, "email")
            if not address or address.lower() in seen: skipped += 1; continue
            seen.add(address.lower()); rows.append((address, row))
        existing = set()
        if seen:
            result = await db.execute(select(func.lower(Lead.email)).where(func.lower(Lead.email).in_(seen)))
            existing = set(result.scalars().all())
        leads = []
        for address, row in rows:
            if address.lower() in existing: skipped += 1; continue
            lead = Lead(email=address, first_name=cell(row, "first_name"), last_name=cell(row, "last_name"), company=cell(row, "company"),
                title=cell(row, "title"), linkedin_url=cell(row, "linkedin_url"))
            db.add(lead); leads.append(lead)
        await db.commit()
        await VerificationService.verify_leads(leads, db)
        if leads: LEADS_IMPORTED.inc(len(leads))
        return {"leads": leads, "skipped": skipped}

    @staticmethod
    async def get_verified_leads(db: AsyncSession, limit: int = 100) -> list[Lead]:
        result = await db.execute(select(Lead).where(Lead.status == LeadStatus.VERIFIED, Lead.do_not_contact == False).limit(limit))
        return result.scalars().all()

    @staticmethod
    async def get_sendable_leads(db: AsyncSession, campaign_id, limit: int = 50) -> list[Lead]:
        """Verified or enriched leads that have not opted out and that this campaign has not emailed."""
        already = select(CampaignLead.lead_id).where(CampaignLead.campaign_id == campaign_id)
        result = await db.execute(select(Lead).where(Lead.status.in_([LeadStatus.VERIFIED, LeadStatus.ENRICHED]), Lead.do_not_contact == False,
            Lead.id.not_in(already)).order_by(Lead.created_at).limit(limit))
        return result.scalars().all()

    @staticmethod
    async def get_all_leads(db: AsyncSession) -> list[Lead]:
        result = await db.execute(select(Lead).order_by(Lead.created_at.desc()))
        return result.scalars().all()
