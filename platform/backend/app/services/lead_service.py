import csv, io, uuid
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, or_
from app.models.lead import Lead, LeadStatus
from app.models.campaign_lead import CampaignLead
from app.models.compliance import Suppression
from app.models.research import Evidence
from app.services import jurisdiction
from app.services.audit import AuditService
from app.services.pacing import zone_or_none
from app.services.suppression import SuppressionService, candidates
from app.services.verification_service import VerificationService
from app.services.observability import LEADS_IMPORTED

class LeadImportError(ValueError):
    """The uploaded file cannot be read as a lead list."""

SUBSCRIBER_TYPES = ("corporate", "individual")

def parse_country(value: str | None) -> str | None:
    """A two-letter country code, or None. UK is accepted for GB. Anything else is dropped, not guessed."""
    value = (value or "").strip().upper()
    if value == "UK": return "GB"
    return value if len(value) == 2 and value.isalpha() else None

def parse_when(value: str | None) -> datetime | None:
    """An ISO date or date-time. A date without a zone is read as UTC."""
    try: when = datetime.fromisoformat((value or "").strip().replace("Z", "+00:00"))
    except ValueError: return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)

class LeadService:
    @staticmethod
    async def import_csv(file_content: bytes, workspace_id: uuid.UUID, db: AsyncSession, file_name: str | None = None) -> dict:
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
            seen.add(address.lower()); rows.append((address, row, reader.line_num))
        existing = set(); blocked = set()
        if seen:
            result = await db.execute(select(func.lower(Lead.email)).where(Lead.workspace_id == workspace_id, func.lower(Lead.email).in_(seen)))
            existing = set(result.scalars().all())
            # Addresses on the suppression list are not imported at all: someone who opted out stays out.
            values = {v for a in seen for v in candidates(a)}
            listed = set((await db.execute(select(Suppression.value).where(Suppression.value.in_(values),
                or_(Suppression.applies_to_all == True, Suppression.workspace_id == workspace_id)))).scalars().all())
            blocked = {a for a in seen if listed.intersection(candidates(a))}
        leads = []; facts = []; suppressed = 0
        where = f"CSV upload {file_name}" if file_name else "CSV upload"
        for address, row, line in rows:
            if address.lower() in existing: skipped += 1; continue
            if address.lower() in blocked: suppressed += 1; continue
            zone = cell(row, "timezone"); kind = (cell(row, "subscriber_type") or "").lower()
            consent_at = parse_when(cell(row, "consent_at")); consent_source = cell(row, "consent_source")
            country = parse_country(cell(row, "country"))
            lead = Lead(workspace_id=workspace_id, email=address, first_name=cell(row, "first_name"), last_name=cell(row, "last_name"), company=cell(row, "company"),
                title=cell(row, "title"), linkedin_url=cell(row, "linkedin_url"), website=(cell(row, "website") or "")[:500] or None,
                # An unknown zone is dropped, not guessed: the campaign's own timezone applies instead.
                timezone=zone if zone_or_none(zone) else None, source=f"{where}, line {line}"[:500],
                country=country, country_from="import" if country else None,
                subscriber_type=kind if kind in SUBSCRIBER_TYPES else None, address_source=(cell(row, "address_source") or "")[:1000] or None,
                # Consent counts only with both a time and where it was given.
                consent_at=consent_at if consent_source else None, consent_source=consent_source[:1000] if consent_at and consent_source else None)
            db.add(lead); leads.append(lead)
            fact = cell(row, "evidence")
            # A fact the user researched themselves, with its source. Without a URL the source is the import.
            if fact: facts.append((lead, fact[:1000], (cell(row, "evidence_url") or "CSV import")[:1000]))
        await db.flush()
        refused = 0
        for lead in leads:
            verdict = jurisdiction.apply(lead); refused += not verdict.allowed
            await AuditService.record(db, workspace_id, "lead_imported", lead=lead, source=lead.source, country=verdict.country, country_from=verdict.country_from,
                subscriber_type=lead.subscriber_type, address_source=lead.address_source, consent_at=lead.consent_at, consent_source=lead.consent_source,
                basis=verdict.basis, refused=verdict.reason)
        for lead, fact, source in facts:
            db.add(Evidence(workspace_id=workspace_id, lead_id=lead.id, kind="manual", text=fact, source_url=source))
            await AuditService.record(db, workspace_id, "evidence_added", lead=lead, text=fact, source_url=source, by="import")
        await db.commit()
        await VerificationService.verify_leads(leads, db)
        if leads: LEADS_IMPORTED.inc(len(leads))
        return {"leads": leads, "skipped": skipped, "suppressed": suppressed, "refused": refused}

    @staticmethod
    async def get_sendable_leads(db: AsyncSession, campaign, limit: int = 50) -> list[Lead]:
        """Leads of the campaign's own workspace that are verified or enriched, have not opted out, are not on
        the suppression list, may be emailed under their country's rules, and that this campaign has not emailed or claimed."""
        already = select(CampaignLead.lead_id).where(CampaignLead.campaign_id == campaign.id)
        result = await db.execute(select(Lead).where(Lead.workspace_id == campaign.workspace_id, Lead.status.in_([LeadStatus.VERIFIED, LeadStatus.ENRICHED]),
            Lead.do_not_contact == False, Lead.send_block.is_(None), SuppressionService.not_suppressed(Lead),
            Lead.id.not_in(already)).order_by(Lead.created_at).limit(limit))
        return result.scalars().all()

    @staticmethod
    async def get_all_leads(workspace_id: uuid.UUID, db: AsyncSession) -> list[Lead]:
        result = await db.execute(select(Lead).where(Lead.workspace_id == workspace_id).order_by(Lead.created_at.desc()))
        return result.scalars().all()
