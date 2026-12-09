import httpx
from app.models.lead import Lead
from app.config import settings

class AdvancedEnrichment:
    @staticmethod
    async def find_email(first_name: str, last_name: str, company: str) -> dict:
        domain = company.lower().replace(" ","") + ".com"
        async with httpx.AsyncClient() as client:
            try:
                r = await client.get("https://api.hunter.io/v2/email-finder", params={"domain":domain,"first_name":first_name,"last_name":last_name,"api_key":settings.hunter_api_key}, timeout=10)
                if r.status_code == 200:
                    d = r.json().get("data",{})
                    return {"email":d.get("email"),"confidence":d.get("score",0)}
            except: pass
        return {"email":None,"confidence":0}
