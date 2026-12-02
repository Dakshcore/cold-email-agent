import httpx
from app.models.lead import Lead

class CRMIntegration:
    @staticmethod
    async def sync_to_hubspot(lead: Lead, api_key: str) -> dict:
        data = {"properties":[{"property":"email","value":lead.email},{"property":"firstname","value":lead.first_name or ""},{"property":"lastname","value":lead.last_name or ""},{"property":"company","value":lead.company or ""},{"property":"jobtitle","value":lead.title or ""}]}
        async with httpx.AsyncClient() as client:
            response = await client.post("https://api.hubapi.com/crm/v3/objects/contacts", json=data, headers={"Authorization":f"Bearer {api_key}","Content-Type":"application/json"}, timeout=15)
            if response.status_code in (200,201): return {"status":"synced","hubspot_id":response.json().get("id")}
            return {"status":"failed","error":response.text}

    @staticmethod
    async def sync_to_salesforce(lead: Lead, instance_url: str, access_token: str) -> dict:
        data = {"Email":lead.email,"FirstName":lead.first_name,"LastName":lead.last_name,"Company":lead.company,"Title":lead.title}
        async with httpx.AsyncClient() as client:
            response = await client.post(f"{instance_url}/services/data/v58.0/sobjects/Lead", json=data, headers={"Authorization":f"Bearer {access_token}"}, timeout=15)
            return response.json()
