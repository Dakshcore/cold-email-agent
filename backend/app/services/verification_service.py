from email_validator import validate_email, EmailNotValidError
from app.models.lead import Lead, LeadStatus

class VerificationService:
    @staticmethod
    async def verify_email(email: str) -> dict:
        try:
            valid = validate_email(email, check_deliverability=False)
            return {"valid": True, "score": 0.9, "suggestion": None}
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
