import json, anthropic
from jinja2 import Template
from app.config import settings
from app.models.lead import Lead
from app.models.campaign import Campaign

class EmailGenerator:
    def __init__(self): self.client = anthropic.Anthropic(api_key=settings.anthropic_api_key)

    async def generate_personalized_email(self, lead: Lead, campaign: Campaign) -> dict:
        ctx = str(lead.enrichment_data) if lead.enrichment_data else "No enrichment data."
        prompt = f"""You are an expert cold email copywriter. Write a highly personalized cold email.
Campaign subject: {campaign.subject_template}
Campaign body: {campaign.body_template}
Prospect: {lead.first_name} {lead.last_name}, {lead.title} at {lead.company}
Enrichment: {ctx}
Instructions: Under 120 words. Sound human. One clear CTA. No phrases like "I hope this email finds you well" or "delve into".
Output JSON: {{"subject": "...", "body_text": "...", "body_html": "..."}}"""
        response = self.client.messages.create(model="claude-3-5-sonnet-20241022", max_tokens=500, temperature=0.7, messages=[{"role":"user","content":prompt}])
        try: return json.loads(response.content[0].text)
        except:
            return {"subject":Template(campaign.subject_template).render(lead=lead),"body_text":Template(campaign.body_template).render(lead=lead),"body_html":f"<p>{Template(campaign.body_template).render(lead=lead)}</p>"}
