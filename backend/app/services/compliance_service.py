import html, ipaddress, uuid
from urllib.parse import urlparse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.models.lead import Lead, LeadStatus
from app.models.campaign_lead import CampaignLead

class SenderIdentityError(Exception):
    """Raised when an email would go out without a real sender name and postal address,
    or with unsubscribe links that the recipient cannot open."""

# Names that only work on your own machine or network, or are reserved for examples.
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".test", ".example", ".invalid", ".example.com", ".example.org", ".example.net")
_PLACEHOLDER_HOSTS = ("example.com", "example.org", "example.net")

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
    def tracking_domain_problem() -> str | None:
        """Why TRACKING_DOMAIN cannot go into a real email, or None when it can."""
        url = urlparse(settings.tracking_domain.strip()); host = (url.hostname or "").lower()
        if url.scheme not in ("http", "https") or not host:
            return "Set TRACKING_DOMAIN to the public address of this API, for example https://mail.yourcompany.com."
        if settings.allow_insecure_tracking_domain: return None
        public = "." in host and host not in _PLACEHOLDER_HOSTS and not host.endswith(_LOCAL_SUFFIXES)
        try: public = ipaddress.ip_address(host).is_global
        except ValueError: pass
        if url.scheme != "https" or not public:
            return ("TRACKING_DOMAIN must be a public https:// address before sending. The unsubscribe link in every email points at it, "
                    "and a recipient cannot open a link to localhost or a private network. "
                    "For local testing only, set ALLOW_INSECURE_TRACKING_DOMAIN=true.")
        return None

    @staticmethod
    def send_blocker() -> str | None:
        """The first reason this install must not send email yet, or None when it may."""
        if not ComplianceService.identity_configured():
            return "Set COMPANY_NAME and COMPANY_ADDRESS before sending. Every email must name its real sender and postal address."
        return ComplianceService.tracking_domain_problem()

    @staticmethod
    def require_identity():
        problem = ComplianceService.send_blocker()
        if problem: raise SenderIdentityError(problem)

    @staticmethod
    def unsubscribe_url(lead_id: str) -> str:
        return f"{settings.tracking_domain}/api/compliance/unsubscribe/{lead_id}"

    @staticmethod
    def generate_can_spam_footer(lead_id: str, reasons: list[str] | tuple = ()) -> str:
        """reasons: sentences (already HTML-escaped) that say why this person got the email, in the wording
        their country's rules need. See jurisdiction.footer_lines."""
        name = html.escape(settings.company_name.strip()); address = html.escape(settings.company_address.strip())
        url = ComplianceService.unsubscribe_url(lead_id)
        why = "".join(f"{line}<br>" for line in reasons)
        return f"<br><br><div style=\"font-size:11px;color:#999;border-top:1px solid #eee;padding-top:10px;\"><p>{name}<br>{address}</p><p>{why}This is a one-to-one business email from {name}.<br><a href=\"{url}\" style=\"color:#999;\">Unsubscribe</a> and you will not be emailed again.</p></div>"

    @staticmethod
    def inject_compliance_footer(html_body: str, lead_id: str, reasons: list[str] | tuple = ()) -> str:
        return html_body + ComplianceService.generate_can_spam_footer(lead_id, reasons)

    @staticmethod
    async def stop_sequences(lead_id: uuid.UUID, db: AsyncSession):
        result = await db.execute(select(CampaignLead).where(CampaignLead.lead_id == lead_id, CampaignLead.active == True))
        for cl in result.scalars().all(): cl.active = False

    @staticmethod
    async def opt_out(lead, db: AsyncSession, how: str):
        """Stop all mail to this lead's address in every workspace, and record when and how they asked.
        how: unsubscribe (the link) or reply (they wrote back asking to stop). The caller commits."""
        from app.services.audit import AuditService
        from app.services.suppression import SuppressionService
        first = not lead.do_not_contact or lead.status != LeadStatus.UNSUBSCRIBED
        lead.do_not_contact = True; lead.status = LeadStatus.UNSUBSCRIBED
        await ComplianceService.stop_sequences(lead.id, db)
        # A second click on the same link changes nothing and is not recorded again.
        if first:
            await AuditService.record(db, lead.workspace_id, "opted_out", lead=lead, how=how)
            await SuppressionService.add(db, lead.workspace_id, lead.email, how, applies_to_all=True, lead=lead)

    @staticmethod
    async def unsubscribe(lead_id: uuid.UUID, db: AsyncSession) -> bool:
        lead = await db.get(Lead, lead_id)
        if not lead: return False
        await ComplianceService.opt_out(lead, db, "unsubscribe")
        await db.commit(); return True
