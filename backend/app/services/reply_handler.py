import imaplib, email, re
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.email_log import EmailLog
from app.models.lead import Lead, LeadStatus
from app.models.campaign_lead import CampaignLead
from app.config import settings
from app.services.retry_service import sync_retry, RetryConfig

class ReplyHandler:
    @staticmethod
    async def check_replies(db: AsyncSession):
        try:
            mail = sync_retry(lambda: imaplib.IMAP4_SSL("imap.gmail.com"), retry_config=RetryConfig(max_retries=2, base_delay=5.0), circuit_breaker_name="imap")
            mail.login(settings.smtp_user, settings.smtp_password); mail.select("inbox")
            status, messages = mail.search(None, "(UNSEEN)")
            if status != "OK": return
            for num in messages[0].split():
                status, data = mail.fetch(num, "(RFC822)")
                if status != "OK": continue
                raw_email = data[0][1]; msg = email.message_from_bytes(raw_email)
                from_ = msg["From"]; match = re.search(r"<([^>]+)>", from_)
                sender_email_addr = match.group(1) if match else from_
                in_reply_to = msg.get("In-Reply-To", ""); references = msg.get("References", "")
                result = await db.execute(select(EmailLog).where((EmailLog.message_id == in_reply_to) | (EmailLog.message_id == references)))
                original_log = result.scalar_one_or_none()
                if original_log:
                    body = ReplyHandler._get_email_body(msg)
                    classification = await ReplyHandler._classify_reply(body)
                    lead = await db.get(Lead, original_log.lead_id)
                    if lead:
                        if classification == "positive":
                            lead.status = LeadStatus.REPLIED
                            cl_result = await db.execute(select(CampaignLead).where(CampaignLead.lead_id == lead.id, CampaignLead.active == True))
                            cl = cl_result.scalar_one_or_none()
                            if cl: cl.active = False
                        elif classification == "negative": lead.do_not_contact = True; lead.status = LeadStatus.UNSUBSCRIBED
                        await db.commit()
                mail.store(num, "+FLAGS", "\\Seen")
            mail.close(); mail.logout()
        except Exception as e: print(f"Reply check error: {e}")

    @staticmethod
    def _get_email_body(msg):
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain": return part.get_payload(decode=True).decode()
        return msg.get_payload(decode=True).decode()

    @staticmethod
    async def _classify_reply(body: str) -> str:
        from anthropic import Anthropic
        client = Anthropic(api_key=settings.anthropic_api_key)
        prompt = f"Classify this cold email reply: positive, negative, out_of_office, wrong_person, neutral.\nReply: {body}\nReturn only the classification word."
        response = client.messages.create(model="claude-3-5-sonnet-20241022", max_tokens=10, messages=[{"role":"user","content":prompt}])
        return response.content[0].text.strip().lower()
