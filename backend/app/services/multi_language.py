import httpx
from app.models.lead import Lead
from app.config import settings

class MultiLanguageService:
    LANGUAGE_PATTERNS = {"es":["españa","méxico","argentina","hola","gracias"],"fr":["france","paris","bonjour","merci"],"de":["deutschland","gmbh","berlin","danke"],"pt":["brasil","portugal","obrigado","olá"],"it":["italia","milano","grazie","buongiorno"],"nl":["nederland","amsterdam","dank","goedemorgen"],"ja":["日本","東京","株式会社"],"ko":["한국","서울","주식회사"]}

    @staticmethod
    def detect_language(lead: Lead) -> str:
        text = f"{lead.company} {lead.title} {str(lead.enrichment_data)}".lower()
        scores = {}
        for lang, patterns in MultiLanguageService.LANGUAGE_PATTERNS.items():
            s = sum(1 for p in patterns if p in text)
            if s > 0: scores[lang] = s
        return max(scores, key=scores.get) if scores else "en"

    @staticmethod
    async def translate_with_deepl(text: str, target_lang: str) -> str:
        async with httpx.AsyncClient() as client:
            try:
                r = await client.post("https://api-free.deepl.com/v2/translate", data={"text":text,"target_lang":target_lang.upper()}, headers={"Authorization":f"DeepL-Auth-Key {settings.deepl_api_key}"}, timeout=10)
                if r.status_code == 200: return r.json()["translations"][0]["text"]
            except: pass
        return text
