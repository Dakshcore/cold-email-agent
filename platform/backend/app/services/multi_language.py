import httpx, re
from app.models.lead import Lead
from app.config import settings

class MultiLanguageService:
    # Only signals that say something about the language: legal forms and native-language words.
    # City and country names are left out on purpose (a "Paris Hilton Hotels" is not a French company).
    LANGUAGE_PATTERNS = {"es":["s.l.","s.a. de c.v.","hola","gracias","españa","méxico"],"fr":["sarl","sas","bonjour","merci","société"],"de":["gmbh","ag & co","deutschland","danke"],"pt":["ltda","obrigado","olá","brasil"],"it":["s.r.l.","s.p.a.","grazie","buongiorno","italia"],"nl":["b.v.","nederland","goedemorgen"],"ja":["日本","東京","株式会社"],"ko":["한국","서울","주식회사"]}

    @staticmethod
    def detect_language(lead: Lead) -> str:
        text = " ".join(str(v) for v in (lead.company, lead.title, lead.enrichment_data) if v).lower()
        scores = {}
        for lang, patterns in MultiLanguageService.LANGUAGE_PATTERNS.items():
            s = sum(1 for p in patterns if (p in text if lang in ("ja", "ko") else re.search(r"(?<!\w)" + re.escape(p) + r"(?!\w)", text)))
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
