import html, uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.models.lead import Lead, LeadStatus
from app.models.campaign_lead import CampaignLead

class SenderIdentityError(Exception):
    """Raised when an email would go out without a real sender name and postal address."""

class _Setting:
    def __init__(self, name): self.name = name
    def __get__(self, obj, owner): return getattr(settings, self.name)

class ComplianceService:
    COMPANY_NAME = _Setting("company_name")
    COMPANY_ADDRESS = _Setting("company_address")

    @staticmethod
    def identity_configured() -> bool:
        return bool(settings.company_name.strip() and settings.company_address.strip())

    @staticmethod
    def require_identity():
        if not ComplianceService.identity_configured():
            raise SenderIdentityError("Set COMPANY_NAME and COMPANY_ADDRESS before sending. Every email must name its real sender and postal address.")

    @staticmethod
    def unsubscribe_url(lead_id: str) -> str:
        return f"{settings.tracking_domain}/api/compliance/unsubscribe/{lead_id}"

    @staticmethod
    def generate_can_spam_footer(lead_id: str) -> str:
        name = html.escape(settings.company_name.strip()); address = html.escape(settings.company_address.strip())
        url = ComplianceService.unsubscribe_url(lead_id)
        return f"<br><br><div style=\"font-size:11px;color:#999;border-top:1px solid #eee;padding-top:10px;\"><p>{name}<br>{address}</p><p>This is a one-to-one business email from {name}.<br><a href=\"{url}\" style=\"color:#999;\">Unsubscribe</a> and you will not be emailed again.</p></div>"

    @staticmethod
    def inject_compliance_footer(html_body: str, lead_id: str) -> str:
        return html_body + ComplianceService.generate_can_spam_footer(lead_id)

    @staticmethod
    async def stop_sequences(lead_id: uuid.UUID, db: AsyncSession):
        result = await db.execute(select(CampaignLead).where(CampaignLead.lead_id == lead_id, CampaignLead.active == True))
        for cl in result.scalars().all(): cl.active = False

    @staticmethod
    async def unsubscribe(lead_id: uuid.UUID, db: AsyncSession) -> bool:
        lead = await db.get(Lead, lead_id)
        if not lead: return False
        lead.do_not_contact = True; lead.status = LeadStatus.UNSUBSCRIBED
        await ComplianceService.stop_sequences(lead.id, db)
        await db.commit(); return True
