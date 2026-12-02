from app.config import settings

class ComplianceService:
    COMPANY_NAME = "Your Company"
    COMPANY_ADDRESS = "123 Main St, Suite 100, San Francisco, CA 94105"

    @staticmethod
    def generate_can_spam_footer(lead_id: str) -> str:
        unsubscribe_url = f"{settings.tracking_domain}/api/compliance/unsubscribe/{lead_id}"
        return f"<br><br><div style=\"font-size:11px;color:#999;border-top:1px solid #eee;padding-top:10px;\"><p>{ComplianceService.COMPANY_NAME}<br>{ComplianceService.COMPANY_ADDRESS}</p><p>You received this email because you expressed interest or have a prior relationship.<br><a href=\"{unsubscribe_url}\" style=\"color:#999;\">Unsubscribe</a> to stop receiving emails.</p></div>"

    @staticmethod
    def inject_compliance_footer(html: str, lead_id: str) -> str:
        return html + ComplianceService.generate_can_spam_footer(lead_id)
