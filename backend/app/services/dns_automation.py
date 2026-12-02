import httpx, dns.resolver
from app.config import settings

class DNSAutomation:
    @staticmethod
    async def setup_domain_cloudflare(domain: str, zone_id: str) -> dict:
        headers = {"Authorization":f"Bearer {settings.cloudflare_api_token}","Content-Type":"application/json"}
        records = [{"type":"TXT","name":"@","content":"v=spf1 include:_spf.google.com ~all","ttl":3600},{"type":"TXT","name":"_dmarc","content":f"v=DMARC1; p=quarantine; rua=mailto:dmarc@{domain}; pct=100","ttl":3600}]
        created = []
        async with httpx.AsyncClient() as client:
            for record in records:
                response = await client.post(f"https://api.cloudflare.com/client/v4/zones/{zone_id}/dns_records", json=record, headers=headers, timeout=10)
                if response.status_code == 200: created.append(response.json()["result"]["id"])
        return {"domain":domain,"records_created":len(created),"status":"configured"}

    @staticmethod
    async def verify_dns(domain: str) -> dict:
        results = {}
        for name, (rtype, rname) in {"SPF":("TXT","@"),"DMARC":("TXT","_dmarc")}.items():
            try:
                answers = dns.resolver.resolve(domain if rname == "@" else f"{rname}.{domain}", rtype)
                results[name] = {"status":"ok","records":[str(a) for a in answers]}
            except Exception as e: results[name] = {"status":"missing","error":str(e)}
        return results
