from app.models.lead import Lead

class CaseStudyMatcher:
    CASE_STUDIES = [
        {"id":"cs1","title":"How a 200-person SaaS company reduced churn by 40%","industry":["saas","technology"],"company_size":(50,500),"pain_points":["churn","retention","customer success"],"url":"/case-studies/saas-churn-reduction"},
        {"id":"cs2","title":"E-commerce brand scales from $2M to $10M ARR","industry":["ecommerce","retail"],"company_size":(10,100),"pain_points":["scaling","revenue growth","marketing"],"url":"/case-studies/ecommerce-scaling"},
        {"id":"cs3","title":"Fintech startup achieves SOC 2 compliance in 6 weeks","industry":["fintech","finance","banking"],"company_size":(10,200),"pain_points":["compliance","security","soc2"],"url":"/case-studies/fintech-soc2"},
    ]

    @staticmethod
    def find_best_match(lead: Lead) -> dict | None:
        enrichment = lead.enrichment_data or {}
        lead_industry = str(enrichment.get("industry") or "").lower()
        lead_size = enrichment.get("company_size") or 0
        if not isinstance(lead_size, (int, float)): lead_size = 0
        best_score, best_match = 0, None
        for cs in CaseStudyMatcher.CASE_STUDIES:
            score = 0
            if any(ind in lead_industry for ind in cs["industry"]): score += 3
            if cs["company_size"][0] <= lead_size <= cs["company_size"][1]: score += 2
            if any(pp in str(enrichment.get("pain_points",[])).lower() for pp in cs["pain_points"]): score += 2
            if score > best_score: best_score = score; best_match = cs
        return best_match if best_score >= 2 else None
