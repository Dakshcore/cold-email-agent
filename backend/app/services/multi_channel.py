import asyncio
from app.models.lead import Lead

class MultiChannelService:
    @staticmethod
    async def send_linkedin_connection(lead: Lead, message: str = None) -> dict:
        default_message = f"Hi {lead.first_name}, I came across your profile and would love to connect."
        return {"channel":"linkedin","action":"connection_request","lead_email":lead.email,"message":message or default_message,"status":"queued"}

    @staticmethod
    async def send_twitter_dm(lead: Lead, message: str) -> dict:
        return {"channel":"twitter","action":"direct_message","lead_email":lead.email,"message":message,"status":"queued"}

    @staticmethod
    async def execute_multi_channel_sequence(lead: Lead, steps: list[dict]) -> list[dict]:
        results = []
        for step in steps:
            channel = step.get("channel"); delay = step.get("delay_hours", 24)
            if channel == "linkedin": results.append(await MultiChannelService.send_linkedin_connection(lead, step.get("message")))
            elif channel == "twitter": results.append(await MultiChannelService.send_twitter_dm(lead, step.get("message")))
            await asyncio.sleep(delay * 3600)
        return results
