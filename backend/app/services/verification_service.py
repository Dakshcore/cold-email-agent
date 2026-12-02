import asyncio
from email_validator import validate_email, EmailNotValidError
from app.config import settings
from app.models.lead import Lead, LeadStatus

class VerificationService:
    @staticmethod
    async def verify_email(email: str) -> dict:
        """Check the address format and, when VERIFY_MX is on, that its domain accepts mail.
        This does not prove the mailbox itself exists."""
        try:
            await asyncio.to_thread(validate_email, email, check_deliverability=settings.verify_mx)
            return {"valid": True, "score": 0.9 if settings.verify_mx else 0.5, "suggestion": None}
        except EmailNotValidError as e:
            return {"valid": False, "score": 0.0, "suggestion": str(e)}

    @staticmethod
    async def verify_leads(leads: list[Lead], db_session):
        for lead in leads:
            result = await VerificationService.verify_email(lead.email)
            lead.email_verified = result["valid"]
            lead.verification_score = result["score"]
            lead.status = LeadStatus.VERIFIED if result["valid"] else LeadStatus.INVALID
        await db_session.commit()
