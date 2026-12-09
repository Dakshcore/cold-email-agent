"""Writes one email for one lead.

With ANTHROPIC_API_KEY set, a model writes it. It is given the lead's researched facts and must open with
exactly one of them, naming which. A second, smaller model call then checks every sentence against the
sources it was given and the sentences no source backs are removed. If the check cannot run, or too
little is left, the campaign's own template is sent instead: text the user wrote is never replaced by
text nobody checked.

Without a key the campaign's templates are used as written."""
import asyncio, html, json, logging, re
import anthropic
from jinja2 import Environment, Template
from app.config import settings
from app.models.lead import Lead
from app.models.campaign import Campaign

logger = logging.getLogger("cold_email_agent")
# A template with tags in it is HTML. Values put into it are escaped.
HTML_TAG = re.compile(r"<(a|p|br|b|i|strong|em|ul|ol|li|div|span)\b[^>]*>", re.I)
HTML_TEMPLATES = Environment(autoescape=True)

# Each follow-up has one job. The writer is told which.
STEP_JOBS = {
    "first": "This is the first email. Open with the one fact you cite and say in a sentence why it made you write. Then one small, specific ask.",
    "value": "This is a follow-up that gives something useful: an idea or observation tied to their situation. Do not repeat the first pitch.",
    "proof": "This is a follow-up that shows proof. Use a result or example only if the campaign text below states it. If it states none, give one concrete reason it would work for them instead.",
    "question": "This is a follow-up that is one short question they can answer in a line. Nothing else.",
    "breakup": "This is the last email. Say plainly it is the last one, leave the door open, no guilt and no pressure.",
}
STEP_TYPES = ("value", "proof", "question", "breakup")
# Numbers like "15 minutes" in the ask are part of the offer, not a claim about anyone.
def _numbers(text: str) -> set[str]:
    return {m.group(0).replace(",", "") for m in re.finditer(r"[$£€]?\d+(?:[.,]\d+)*%?", text) if not re.match(r"\s*-?\s*min", text[m.end():], re.I)}

class EmailGenerator:
    def __init__(self):
        self.client = anthropic.Anthropic(api_key=settings.anthropic_api_key) if settings.anthropic_api_key else None

    @staticmethod
    def _to_html(text: str) -> str:
        return "".join(f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>" for p in re.split(r"\n\s*\n", text.strip()) if p)

    @staticmethod
    def _html_to_text(markup: str) -> str:
        """The plain-text part of an HTML template: links become "text (url)", tags go, line breaks stay."""
        text = re.sub(r"""<a\b[^>]*\bhref\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""", lambda m: f"{m[2]} ({html.unescape(m[1])})", markup, flags=re.I | re.S)
        text = re.sub(r"<br\s*/?>|</p>", "\n", text, flags=re.I)
        return re.sub(r"\n{3,}", "\n\n", re.sub(r"<[^>]+>", "", text)).strip()

    @staticmethod
    def _texts(campaign, step: dict | None, variant: dict | None) -> tuple[str, str]:
        """The subject and body the user wrote for this email: the A/B variant's, the step's or the campaign's."""
        subject = (variant or {}).get("subject") or (step or {}).get("subject_template") or campaign.subject_template
        body = (variant or {}).get("body_template") or (step or {}).get("body_template") or campaign.body_template
        return subject, body

    @staticmethod
    def _from_templates(lead: Lead, campaign: Campaign, evidence=None, step=None, variant=None) -> dict:
        subject_t, body_t = EmailGenerator._texts(campaign, step, variant)
        fact = evidence[0] if evidence else None
        body = Template(body_t).render(lead=lead, evidence=fact).strip()
        html_body = None
        if HTML_TAG.search(body_t):
            # The user wrote HTML (a link, say): keep their markup, escape what comes from the lead and the research.
            html_body = HTML_TEMPLATES.from_string(body_t).render(lead=lead, evidence=fact).strip()
            body = Template(EmailGenerator._html_to_text(body_t)).render(lead=lead, evidence=fact).strip()
        # A template only cites a fact when it actually prints one.
        cited = fact if fact is not None and "evidence" in body_t else None
        return {"subject": Template(subject_t).render(lead=lead, evidence=fact).strip(), "body_text": body, "body_html": html_body or EmailGenerator._to_html(body),
                "evidence_id": cited.id if cited else None, "evidence_url": cited.source_url if cited else None,
                "step_type": (step or {}).get("type", "value") if step else "first", "claim_check": {"by": "template", "removed": []}}

    @staticmethod
    def _parse(text: str) -> dict | None:
        """Read the JSON object out of a model reply, with or without a code fence around it."""
        match = re.search(r"\{.*\}", text, re.S)
        if not match: return None
        try: data = json.loads(match.group(0))
        except ValueError: return None
        if not isinstance(data, dict) or not all(isinstance(data.get(k), str) and data[k].strip() for k in ("subject", "body_text")): return None
        return data

    def _ask(self, model: str, prompt: str, max_tokens: int) -> str:
        response = self.client.messages.create(model=model, max_tokens=max_tokens, messages=[{"role": "user", "content": prompt}])
        return "".join(b.text for b in response.content if getattr(b, "type", "text") == "text")

    @staticmethod
    def sentences(text: str) -> list[str]:
        return [s.strip() for p in re.split(r"\n\s*\n|\n", text) for s in re.split(r"(?<=[.!?])\s+", p) if s.strip()]

    @staticmethod
    def unsourced_numbers(text: str, sources: str) -> list[str]:
        """Sentences with a number, amount or percentage that appears in none of the sources."""
        known = _numbers(sources)
        return [s for s in EmailGenerator.sentences(text) if _numbers(s) - known]

    @staticmethod
    def _remove(text: str, bad: list[str]) -> str:
        for s in bad: text = text.replace(s, "")
        text = re.sub(r"[ \t]+\n", "\n", re.sub(r"[ \t]{2,}", " ", text))
        return re.sub(r"\n{3,}", "\n\n", text).strip()

    async def check_claims(self, subject: str, body: str, sources: str) -> tuple[str, str, list[str]]:
        """Remove every sentence that states something the sources do not back. Raises when the check cannot run."""
        removed = EmailGenerator.unsourced_numbers(f"{subject}\n{body}", sources)
        prompt = f"""You check a cold email before it is sent. Below are the only sources the writer had, then the email.
List every sentence of the email that states a fact about the recipient, their company, the sender or the sender's company
that the sources do not support. Greetings, questions, offers, requests and opinions are not facts; do not list them.
Copy each sentence exactly as written. Return only JSON: {{"unsupported": ["...", "..."]}}

SOURCES:
{sources[:6000]}

EMAIL:
Subject: {subject}

{body}"""
        data = None
        reply = await asyncio.to_thread(self._ask, settings.anthropic_check_model, prompt, 1024)
        match = re.search(r"\{.*\}", reply, re.S)
        if match:
            try: data = json.loads(match.group(0))
            except ValueError: data = None
        if not isinstance(data, dict) or not isinstance(data.get("unsupported"), list): raise ValueError("The claim check gave no usable answer")
        found = EmailGenerator.sentences(f"{subject}\n{body}")
        for s in data["unsupported"]:
            s = str(s).strip().removeprefix("Subject:").strip()
            if s in found and s not in removed: removed.append(s)
        if subject in removed or any(r in subject for r in removed): subject = ""
        return subject, EmailGenerator._remove(body, removed), removed

    async def generate_personalized_email(self, lead: Lead, campaign: Campaign, evidence=None, step: dict | None = None, variant: dict | None = None) -> dict:
        evidence = list(evidence or [])[:5]
        fallback = EmailGenerator._from_templates(lead, campaign, evidence, step, variant)
        if self.client is None: return fallback
        step_type = fallback["step_type"]; subject_t, body_t = EmailGenerator._texts(campaign, step, variant)
        facts = "\n".join(f"E{i + 1}: {e.text} (source: {e.source_url})" for i, e in enumerate(evidence)) or "None."
        cite = ('Open with exactly one of the facts above and put its label in "evidence", for example "E1". Use no other fact about them.'
                if evidence else 'There are no researched facts. Say nothing about them beyond their name, title and company, and set "evidence" to null.')
        prompt = f"""Write one cold email from a real person to {lead.first_name or 'the recipient'}.
{STEP_JOBS.get(step_type, STEP_JOBS['value'])}
Recipient: {lead.first_name or ''} {lead.last_name or ''}, {lead.title or 'unknown title'} at {lead.company or 'unknown company'}
Researched facts about them:
{facts}
{cite}
The sender's own offer, in their words. Do not add claims about the sender beyond these:
Subject: {subject_t}
{body_t}
Under 120 words. Plain text. Sound like a person. One clear ask.
Return only JSON: {{"subject": "...", "body_text": "...", "evidence": "E1" or null}}"""
        try:
            data = EmailGenerator._parse(await asyncio.to_thread(self._ask, settings.anthropic_model, prompt, 4000))
            if data is None: raise ValueError("The writer gave no usable email")
            label = data.get("evidence"); fact = None
            if evidence:
                index = int(str(label).strip().upper().lstrip("E")) - 1 if label and re.fullmatch(r"\s*[Ee]?\d+\s*", str(label)) else -1
                if not 0 <= index < len(evidence): raise ValueError("The email did not cite one of the researched facts")
                fact = evidence[index]
            subject = variant["subject"] if variant and variant.get("subject") else data["subject"].strip()
            sources = "\n".join([f"Recipient: {lead.first_name} {lead.last_name}, {lead.title} at {lead.company}", *(e.text for e in evidence),
                                 f"Sender: {campaign.sender_name}", subject_t, body_t])
            checked_subject, body, removed = await self.check_claims(subject, data["body_text"].strip(), sources)
            if len(EmailGenerator.sentences(body)) < 2: raise ValueError("Too little was left after the claim check")
            # The cited fact must still be there: at least one of its own words, not the research wording around it.
            words = [w for w in re.findall(r"\w{5,}", fact.text) if w.lower() not in ("published", "describes", "itself", "homepage", "headline", "loads")] if fact else []
            if fact is not None and words and not any(w.lower() in body.lower() for w in words): raise ValueError("The cited fact was removed by the claim check")
        except Exception as e:
            logger.warning("Model-written email not used, sending the campaign template: %s", e); return fallback
        return {"subject": checked_subject or Template(subject_t).render(lead=lead, evidence=fact).strip(), "body_text": body, "body_html": EmailGenerator._to_html(body),
                "evidence_id": fact.id if fact else None, "evidence_url": fact.source_url if fact else None, "step_type": step_type,
                "claim_check": {"by": settings.anthropic_check_model, "removed": removed}}
