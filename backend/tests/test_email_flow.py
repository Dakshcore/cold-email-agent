"""HTTP checks that need no database: routes answer, and data routes refuse callers who are not signed in."""
import uuid
import pytest
from httpx import AsyncClient, ASGITransport
from app.main import app

def client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

@pytest.mark.asyncio
async def test_health():
    async with client() as c:
        response = await c.get("/api/health")
        assert response.status_code == 200

@pytest.mark.asyncio
async def test_lead_upload_requires_login():
    async with client() as c:
        csv_content = "email,first_name,last_name,company\ntest@example.com,John,Doe,Acme"
        response = await c.post("/api/leads/upload-csv", files={"file":("leads.csv",csv_content)})
        assert response.status_code == 401

@pytest.mark.asyncio
@pytest.mark.parametrize("method,path", [
    ("GET", "/api/leads/"), ("GET", "/api/campaigns/"), ("POST", f"/api/campaigns/{uuid.uuid4()}/send"),
    ("GET", "/api/analytics/dashboard"), ("GET", "/api/review/pending"), ("GET", "/metrics"),
])
async def test_data_routes_require_login(method, path):
    async with client() as c:
        assert (await c.request(method, path)).status_code == 401
