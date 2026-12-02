from app.models.lead import Lead

class LeadScoring:
    WEIGHTS = {"email_valid":20,"has_linkedin":10,"has_title":5,"decision_maker_title":15,"company_size":10,"has_enrichment":10,"industry_match":10,"tech_stack_match":10,"recent_funding":10}
    DECISION_MAKER_TITLES = {"ceo","cto","cfo","coo","cmo","vp","head of","director","founder","president","chief","svp","evp","managing director","partner","principal","owner"}

    @staticmethod
    def score_lead(lead: Lead, ideal_company_size: tuple = (10, 1000), target_industries: list = None) -> dict:
        score = 0; breakdown = {}
        if lead.email_verified: score += LeadScoring.WEIGHTS["email_valid"]; breakdown["email_valid"] = LeadScoring.WEIGHTS["email_valid"]
        if lead.linkedin_url: score += LeadScoring.WEIGHTS["has_linkedin"]; breakdown["has_linkedin"] = LeadScoring.WEIGHTS["has_linkedin"]
        if lead.title:
            score += LeadScoring.WEIGHTS["has_title"]; breakdown["has_title"] = LeadScoring.WEIGHTS["has_title"]
            if any(dm in lead.title.lower() for dm in LeadScoring.DECISION_MAKER_TITLES): score += LeadScoring.WEIGHTS["decision_maker_title"]; breakdown["decision_maker_title"] = LeadScoring.WEIGHTS["decision_maker_title"]
        enrichment = lead.enrichment_data or {}
        company_size = enrichment.get("company_size") or 0
        if not isinstance(company_size, (int, float)): company_size = 0
        if ideal_company_size[0] <= company_size <= ideal_company_size[1]: score += LeadScoring.WEIGHTS["company_size"]; breakdown["company_size"] = LeadScoring.WEIGHTS["company_size"]
        industry = str(enrichment.get("industry") or "")
        if target_industries and any(ti.lower() in industry.lower() for ti in target_industries): score += LeadScoring.WEIGHTS["industry_match"]; breakdown["industry_match"] = LeadScoring.WEIGHTS["industry_match"]
        if enrichment.get("tech_stack"): score += LeadScoring.WEIGHTS["tech_stack_match"]; breakdown["tech_stack_match"] = LeadScoring.WEIGHTS["tech_stack_match"]
        if enrichment.get("recent_funding"): score += LeadScoring.WEIGHTS["recent_funding"]; breakdown["recent_funding"] = LeadScoring.WEIGHTS["recent_funding"]
        if enrichment: score += LeadScoring.WEIGHTS["has_enrichment"]; breakdown["has_enrichment"] = LeadScoring.WEIGHTS["has_enrichment"]
        return {"total_score":min(score,100),"breakdown":breakdown,"tier":"A" if score>=70 else "B" if score>=40 else "C"}
