import csv, io
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.lead import Lead, LeadStatus
from app.services.verification_service import VerificationService

class LeadService:
    @staticmethod
    async def import_csv(file_content: bytes, db: AsyncSession) -> list[Lead]:
        reader = csv.DictReader(io.StringIO(file_content.decode()))
        leads = []
        for row in reader:
            lead = Lead(email=row.get("email","").strip(), first_name=row.get("first_name","").strip() or None,
                last_name=row.get("last_name","").strip() or None, company=row.get("company","").strip() or None,
                title=row.get("title","").strip() or None, linkedin_url=row.get("linkedin_url","").strip() or None)
            db.add(lead); leads.append(lead)
        await db.commit()
        await VerificationService.verify_leads(leads, db)
        return leads

    @staticmethod
    async def get_verified_leads(db: AsyncSession, limit: int = 100) -> list[Lead]:
        result = await db.execute(select(Lead).where(Lead.status == LeadStatus.VERIFIED, Lead.do_not_contact == False).limit(limit))
        return result.scalars().all()

    @staticmethod
    async def get_all_leads(db: AsyncSession) -> list[Lead]:
        result = await db.execute(select(Lead).order_by(Lead.created_at.desc()))
        return result.scalars().all()
