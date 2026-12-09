class PersonaService:
    PERSONAS = {
        "technical_founder":{"name":"Alex Chen","role":"Former CTO turned founder","tone":"direct, technical, no fluff","style_rules":["Use short sentences","Reference specific technical challenges","Never use buzzwords","Show you did your homework on their stack"],"signature":"Alex"},
        "sales_leader":{"name":"Sarah Mitchell","role":"VP of Sales with 15 years experience","tone":"confident, results-oriented, peer-to-peer","style_rules":["Lead with numbers and results","Use sales terminology naturally","Keep it brief","Reference quota attainment or pipeline metrics"],"signature":"Sarah"},
        "growth_marketer":{"name":"Jordan Park","role":"Growth marketer who has scaled 3 startups","tone":"casual, data-driven, growth-minded","style_rules":["Use growth/marketing terminology","Reference specific metrics or experiments","Keep it conversational","Show genuine curiosity about their approach"],"signature":"Jordan"},
    }

    @staticmethod
    def get_persona(persona_key: str) -> dict:
        return PersonaService.PERSONAS.get(persona_key, PersonaService.PERSONAS["technical_founder"])

    @staticmethod
    def get_persona_prompt(persona: dict) -> str:
        rules = "\n".join(f"- {rule}" for rule in persona["style_rules"])
        return f"You are writing as {persona['name']}, {persona['role']}.\nYour tone is {persona['tone']}.\nStyle rules:\n{rules}\nSign your emails as: {persona['signature']}"
