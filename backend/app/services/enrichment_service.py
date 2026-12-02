import asyncio, httpx
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.lead import Lead, LeadStatus
from app.config import settings

class EnrichmentService:
    def __init__(self): self.browser = None; self.context = None; self.playwright = None

    async def start_browser(self):
        from playwright.async_api import async_playwright
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(headless=True)
        self.context = await self.browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")

    async def stop_browser(self):
        if self.context: await self.context.close()
        if self.browser: await self.browser.close()
        if self.playwright: await self.playwright.stop()

    async def enrich_lead(self, lead: Lead, db: AsyncSession) -> dict:
        enrichment = {}
        if lead.linkedin_url and settings.enable_linkedin_enrichment:
            if settings.proxycurl_api_key: linkedin_data = await self._scrape_linkedin_api(lead.linkedin_url)
            else: linkedin_data = await self._scrape_linkedin(lead.linkedin_url)
            enrichment.update(linkedin_data)
        if lead.company and settings.firecrawl_api_key:
            company_data = await self._scrape_company(lead.company)
            enrichment.update(company_data)
        lead.enrichment_data = enrichment; lead.status = LeadStatus.ENRICHED
        await db.commit(); return enrichment

    async def _scrape_linkedin_api(self, url: str) -> dict:
        async with httpx.AsyncClient() as client:
            try:
                r = await client.get("https://nubela.co/proxycurl/api/v2/linkedin", params={"linkedin_profile_url":url}, headers={"Authorization":f"Bearer {settings.proxycurl_api_key}"}, timeout=30)
                if r.status_code == 200:
                    d = r.json()
                    return {"linkedin_headline":d.get("headline"),"linkedin_about":d.get("summary"),"linkedin_experiences":[{"title":e.get("title"),"company":e.get("company")} for e in d.get("experiences",[])[:3]],"company_size":d.get("company",{}).get("company_size"),"industry":d.get("industry"),"skills":d.get("skills",[])[:10]}
            except: pass
        return {"linkedin_error":"API unavailable"}

    async def _scrape_linkedin(self, url: str) -> dict:
        page = await self.context.new_page()
        try:
            await page.goto(url, wait_until="networkidle", timeout=15000)
            headline = await page.text_content(".text-body-medium")
            about_el = await page.query_selector("#about ~ div")
            about = await about_el.text_content() if about_el else None
            exps = []
            for exp in (await page.query_selector_all(".experience-item"))[:3]:
                t = await exp.query_selector(".experience-item__title")
                c = await exp.query_selector(".experience-item__subtitle")
                exps.append({"title":await t.text_content() if t else "","company":await c.text_content() if c else ""})
            return {"linkedin_headline":headline,"linkedin_about":about,"linkedin_experiences":exps}
        except Exception as e: return {"linkedin_error":str(e)}
        finally: await page.close()

    async def _scrape_company(self, company_name: str) -> dict:
        try:
            from firecrawl import FirecrawlApp
            app = FirecrawlApp(api_key=settings.firecrawl_api_key)
            domain = company_name.lower().replace(" ","") + ".com"
            result = app.scrape_url(f"https://{domain}", params={"formats":["markdown"],"onlyMainContent":True})
            return {"company_website_content":result.get("markdown","")[:2000]}
        except: return {"company_website_content":"Not available"}

    async def batch_enrich(self, leads: list[Lead], db: AsyncSession):
        use_browser = settings.enable_linkedin_enrichment and not settings.proxycurl_api_key
        if use_browser: await self.start_browser()
        tasks = [self.enrich_lead(lead, db) for lead in leads]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        if use_browser: await self.stop_browser()
        return results
