import csv, io, uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.models.lead import Lead, LeadStatus
from app.models.campaign_lead import CampaignLead
from app.models.research import Evidence
from app.services.pacing import zone_or_none
from app.services.verification_service import VerificationService
from app.services.observability import LEADS_IMPORTED

class LeadImportError(ValueError):
    """The uploaded file cannot be read as a lead list."""

class LeadService:
    @staticmethod
    async def import_csv(file_content: bytes, workspace_id: uuid.UUID, db: AsyncSession) -> dict:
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
            result = await db.execute(select(func.lower(Lead.email)).where(Lead.workspace_id == workspace_id, func.lower(Lead.email).in_(seen)))
            existing = set(result.scalars().all())
        leads = []; facts = []
        for address, row in rows:
            if address.lower() in existing: skipped += 1; continue
            zone = cell(row, "timezone")
            lead = Lead(workspace_id=workspace_id, email=address, first_name=cell(row, "first_name"), last_name=cell(row, "last_name"), company=cell(row, "company"),
                title=cell(row, "title"), linkedin_url=cell(row, "linkedin_url"), website=(cell(row, "website") or "")[:500] or None,
                # An unknown zone is dropped, not guessed: the campaign's own timezone applies instead.
                timezone=zone if zone_or_none(zone) else None)
            db.add(lead); leads.append(lead)
            fact = cell(row, "evidence")
            # A fact the user researched themselves, with its source. Without a URL the source is the import.
            if fact: facts.append((lead, fact[:1000], (cell(row, "evidence_url") or "CSV import")[:1000]))
        await db.flush()
        for lead, fact, source in facts: db.add(Evidence(workspace_id=workspace_id, lead_id=lead.id, kind="manual", text=fact, source_url=source))
        await db.commit()
        await VerificationService.verify_leads(leads, db)
        if leads: LEADS_IMPORTED.inc(len(leads))
        return {"leads": leads, "skipped": skipped}

    @staticmethod
    async def get_sendable_leads(db: AsyncSession, campaign, limit: int = 50) -> list[Lead]:
        """Leads of the campaign's own workspace that are verified or enriched, have not opted out
        and that this campaign has not emailed or claimed."""
        already = select(CampaignLead.lead_id).where(CampaignLead.campaign_id == campaign.id)
        result = await db.execute(select(Lead).where(Lead.workspace_id == campaign.workspace_id, Lead.status.in_([LeadStatus.VERIFIED, LeadStatus.ENRICHED]), Lead.do_not_contact == False,
            Lead.id.not_in(already)).order_by(Lead.created_at).limit(limit))
        return result.scalars().all()

    @staticmethod
    async def get_all_leads(workspace_id: uuid.UUID, db: AsyncSession) -> list[Lead]:
        result = await db.execute(select(Lead).where(Lead.workspace_id == workspace_id).order_by(Lead.created_at.desc()))
        return result.scalars().all()
