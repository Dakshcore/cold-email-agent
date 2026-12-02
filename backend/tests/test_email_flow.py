import pytest
from httpx import AsyncClient, ASGITransport
from app.main import app

@pytest.mark.asyncio
async def test_health():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/health")
        assert response.status_code == 200

@pytest.mark.asyncio
async def test_lead_upload():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        csv_content = "email,first_name,last_name,company\ntest@example.com,John,Doe,Acme"
        response = await client.post("/api/leads/upload-csv", files={"file":("leads.csv",csv_content)})
        assert response.status_code == 200
