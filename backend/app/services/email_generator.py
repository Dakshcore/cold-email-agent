import asyncio, html, json, logging, re
import anthropic
from jinja2 import Template
from app.config import settings
from app.models.lead import Lead
from app.models.campaign import Campaign

logger = logging.getLogger("cold_email_agent")

class EmailGenerator:
    def __init__(self):
        # Without a key there is no model to call: the campaign's own templates are used as written.
        self.client = anthropic.Anthropic(api_key=settings.anthropic_api_key) if settings.anthropic_api_key else None

    @staticmethod
    def _from_templates(lead: Lead, campaign: Campaign) -> dict:
        body = Template(campaign.body_template).render(lead=lead)
        return {"subject":Template(campaign.subject_template).render(lead=lead),"body_text":body,"body_html":EmailGenerator._to_html(body)}

    @staticmethod
    def _to_html(text: str) -> str:
        return "".join(f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>" for p in re.split(r"\n\s*\n", text.strip()) if p)

    @staticmethod
    def _parse(text: str) -> dict | None:
        """Read the JSON object out of a model reply, with or without a code fence around it."""
        match = re.search(r"\{.*\}", text, re.S)
        if not match: return None
        try: data = json.loads(match.group(0))
        except ValueError: return None
        if not isinstance(data, dict) or not all(isinstance(data.get(k), str) and data[k].strip() for k in ("subject", "body_text")): return None
        if not isinstance(data.get("body_html"), str) or not data["body_html"].strip(): data["body_html"] = EmailGenerator._to_html(data["body_text"])
        return {"subject":data["subject"],"body_text":data["body_text"],"body_html":data["body_html"]}

    async def generate_personalized_email(self, lead: Lead, campaign: Campaign) -> dict:
        if self.client is None: return EmailGenerator._from_templates(lead, campaign)
        ctx = str(lead.enrichment_data) if lead.enrichment_data else "No enrichment data."
        prompt = f"""You are an expert cold email copywriter. Write a highly personalized cold email.
Campaign subject: {campaign.subject_template}
Campaign body: {campaign.body_template}
Prospect: {lead.first_name} {lead.last_name}, {lead.title} at {lead.company}
Enrichment: {ctx}
Instructions: Under 120 words. Sound human. One clear CTA. No phrases like "I hope this email finds you well" or "delve into".
Use only facts given above. Do not invent anything about the prospect or the sender.
Output JSON: {{"subject": "...", "body_text": "...", "body_html": "..."}}"""
        try:
            response = await asyncio.to_thread(self.client.messages.create, model=settings.anthropic_model, max_tokens=4000, messages=[{"role":"user","content":prompt}])
            text = "".join(b.text for b in response.content if getattr(b, "type", "text") == "text")
        except Exception as e:
            logger.warning("Email generation failed, using the campaign template: %s", e); text = ""
        return EmailGenerator._parse(text) or EmailGenerator._from_templates(lead, campaign)
