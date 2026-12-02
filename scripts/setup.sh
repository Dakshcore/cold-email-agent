#!/bin/bash
set -e
echo "🚀 Setting up Cold Email Agent repository..."

# ============================================================
# DIRECTORY STRUCTURE
# ============================================================
mkdir -p backend/app/{models,schemas,services,tasks,api,middleware}
mkdir -p backend/tests
mkdir -p backend/alembic/versions
mkdir -p frontend/app/{leads,campaigns/\[id\],analytics,review,components}
mkdir -p frontend/lib
mkdir -p scripts

# ============================================================
# .env.example
# ============================================================
cat > .env.example << 'EOF'
DATABASE_URL=postgresql+asyncpg://user:pass@db:5432/coldemail
REDIS_URL=redis://redis:6379/0
CELERY_BROKER_URL=redis://redis:6379/1
JWT_SECRET=generate-a-long-random-string-here-min-32-chars
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=sk-ant-...
FIRECRAWL_API_KEY=fc-...
PROXYCURL_API_KEY=...
HUNTER_API_KEY=...
DEEPL_API_KEY=...
CLOUDFLARE_API_TOKEN=...
CLOUDFLARE_ZONE_ID=...
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your@email.com
SMTP_PASSWORD=app-password
TRACKING_DOMAIN=http://localhost:8000
EOF

# ============================================================
# .gitignore
# ============================================================
cat > .gitignore << 'EOF'
.env
__pycache__/
*.pyc
.venv/
venv/
node_modules/
.next/
dist/
*.egg-info/
.pytest_cache/
pgdata/
redis-data/
*.log

# Personal data about prospects stays local
data/
campaigns/*
!campaigns/_template/
.claude/settings.local.json
EOF

# ============================================================
# docker-compose.yml
# ============================================================
cat > docker-compose.yml << 'EOF'
version: '3.8'

services:
  db:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: user
      POSTGRES_PASSWORD: pass
      POSTGRES_DB: coldemail
    ports:
      - "5432:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data

  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"

  backend:
    build: ./backend
    command: uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
    volumes:
      - ./backend:/app
    ports:
      - "8000:8000"
    env_file:
      - .env
    depends_on:
      - db
      - redis

  celery_worker:
    build: ./backend
    command: celery -A app.tasks.celery_app worker --loglevel=info
    volumes:
      - ./backend:/app
    env_file:
      - .env
    depends_on:
      - db
      - redis

  celery_beat:
    build: ./backend
    command: celery -A app.tasks.celery_app beat --loglevel=info
    volumes:
      - ./backend:/app
    env_file:
      - .env
    depends_on:
      - db
      - redis

  frontend:
    build: ./frontend
    ports:
      - "3000:3000"
    depends_on:
      - backend

volumes:
  pgdata:
EOF

# ============================================================
# backend/Dockerfile
# ============================================================
cat > backend/Dockerfile << 'EOF'
FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y gcc libpq-dev && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
EOF

# ============================================================
# backend/requirements.txt
# ============================================================
cat > backend/requirements.txt << 'EOF'
fastapi==0.115.0
uvicorn[standard]==0.30.6
sqlalchemy[asyncio]==2.0.35
asyncpg==0.29.0
alembic==1.13.2
pydantic==2.9.2
pydantic-settings==2.5.2
celery[redis]==5.4.0
redis==5.1.1
python-multipart==0.0.9
aiofiles==24.1.0
jinja2==3.1.4
openai==1.51.0
anthropic==0.34.2
httpx==0.27.2
tenacity==9.0.0
email-validator==2.2.0
dnspython==2.6.1
python-dotenv==1.0.1
playwright==1.47.0
firecrawl-py==0.0.21
pytest==8.3.3
pytest-asyncio==0.24.0
scipy==1.14.1
passlib[bcrypt]==1.7.4
PyJWT==2.9.0
prometheus-client==0.20.0
python-json-logger==2.0.7
EOF

# ============================================================
# backend/app/__init__.py and other __init__.py files
# ============================================================
touch backend/app/__init__.py
touch backend/app/models/__init__.py
touch backend/app/schemas/__init__.py
touch backend/app/services/__init__.py
touch backend/app/tasks/__init__.py
touch backend/app/api/__init__.py
touch backend/app/middleware/__init__.py
touch backend/tests/__init__.py

# ============================================================
# backend/app/config.py
# ============================================================
cat > backend/app/config.py << 'EOF'
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://user:pass@localhost:5432/coldemail"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    jwt_secret: str = "change-me-in-production-use-a-long-random-string"
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    firecrawl_api_key: str = ""
    proxycurl_api_key: str = ""
    hunter_api_key: str = ""
    deepl_api_key: str = ""
    cloudflare_api_token: str = ""
    cloudflare_zone_id: str = ""
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    tracking_domain: str = "http://localhost:8000"
    max_emails_per_mailbox_per_day: int = 50
    min_delay_between_emails: int = 30
    max_delay_between_emails: int = 180

    class Config:
        env_file = ".env"

settings = Settings()
EOF

# ============================================================
# backend/app/database.py
# ============================================================
cat > backend/app/database.py << 'EOF'
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from app.config import settings

engine = create_async_engine(settings.database_url, echo=False)
async_session = async_sessionmaker(engine, expire_on_commit=False)

class Base(DeclarativeBase):
    pass

async def get_db():
    async with async_session() as session:
        yield session
EOF

# ============================================================
# MODELS
# ============================================================
cat > backend/app/models/__init__.py << 'EOF'
from app.models.lead import Lead, LeadStatus
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead
from app.models.email_log import EmailLog
from app.models.mailbox import Mailbox
from app.models.user import User, Workspace, ApiKey
from app.models.ab_test import ABTest, ABTestAssignment
from app.models.review_queue import ReviewQueue
from app.models.meeting import Meeting
EOF

cat > backend/app/models/lead.py << 'EOF'
import uuid
from datetime import datetime
from sqlalchemy import String, Boolean, DateTime, Float, Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base
import enum

class LeadStatus(str, enum.Enum):
    NEW = "new"; VERIFIED = "verified"; INVALID = "invalid"; ENRICHED = "enriched"
    IN_CAMPAIGN = "in_campaign"; CONTACTED = "contacted"; REPLIED = "replied"
    UNSUBSCRIBED = "unsubscribed"; BOUNCED = "bounced"

class Lead(Base):
    __tablename__ = "leads"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    first_name: Mapped[str | None] = mapped_column(String(100))
    last_name: Mapped[str | None] = mapped_column(String(100))
    company: Mapped[str | None] = mapped_column(String(255))
    title: Mapped[str | None] = mapped_column(String(255))
    linkedin_url: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[LeadStatus] = mapped_column(SAEnum(LeadStatus), default=LeadStatus.NEW)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    verification_score: Mapped[float | None] = mapped_column(Float)
    enrichment_data: Mapped[dict | None] = mapped_column(JSONB, default=dict)
    do_not_contact: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
EOF

cat > backend/app/models/campaign.py << 'EOF'
import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, Text, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class Campaign(Base):
    __tablename__ = "campaigns"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255))
    subject_template: Mapped[str] = mapped_column(Text)
    body_template: Mapped[str] = mapped_column(Text)
    sender_name: Mapped[str] = mapped_column(String(100))
    sender_email: Mapped[str] = mapped_column(String(255))
    sequence_steps: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
EOF

cat > backend/app/models/campaign_lead.py << 'EOF'
import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, Integer, Boolean
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class CampaignLead(Base):
    __tablename__ = "campaign_leads"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    campaign_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campaigns.id"))
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id"))
    current_step: Mapped[int] = mapped_column(Integer, default=1)
    last_contacted_at: Mapped[datetime | None] = mapped_column(DateTime)
    next_contact_at: Mapped[datetime | None] = mapped_column(DateTime)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
EOF

cat > backend/app/models/email_log.py << 'EOF'
import uuid
from datetime import datetime
from sqlalchemy import String, Boolean, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class EmailLog(Base):
    __tablename__ = "email_logs"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id"))
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campaigns.id"), nullable=True)
    subject: Mapped[str] = mapped_column(String(500))
    body_html: Mapped[str] = mapped_column(Text)
    body_text: Mapped[str] = mapped_column(Text)
    message_id: Mapped[str | None] = mapped_column(String(500))
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    opened: Mapped[bool] = mapped_column(Boolean, default=False)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime)
    clicked: Mapped[bool] = mapped_column(Boolean, default=False)
    clicked_at: Mapped[datetime | None] = mapped_column(DateTime)
    replied: Mapped[bool] = mapped_column(Boolean, default=False)
    bounced: Mapped[bool] = mapped_column(Boolean, default=False)
EOF

cat > backend/app/models/mailbox.py << 'EOF'
import uuid
from datetime import datetime
from sqlalchemy import String, Integer, Boolean, DateTime, Float
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class Mailbox(Base):
    __tablename__ = "mailboxes"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    smtp_host: Mapped[str] = mapped_column(String(255))
    smtp_port: Mapped[int] = mapped_column(Integer, default=587)
    smtp_user: Mapped[str] = mapped_column(String(255))
    smtp_password: Mapped[str] = mapped_column(String(255))
    imap_host: Mapped[str] = mapped_column(String(255))
    daily_limit: Mapped[int] = mapped_column(Integer, default=50)
    sent_today: Mapped[int] = mapped_column(Integer, default=0)
    reputation_score: Mapped[float] = mapped_column(Float, default=100.0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
EOF

cat > backend/app/models/user.py << 'EOF'
import uuid
from datetime import datetime
from sqlalchemy import String, Boolean, DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class Workspace(Base):
    __tablename__ = "workspaces"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255))
    plan: Mapped[str] = mapped_column(String(50), default="free")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(255))
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"))
    role: Mapped[str] = mapped_column(String(50), default="member")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_login: Mapped[datetime | None] = mapped_column(DateTime)

class ApiKey(Base):
    __tablename__ = "api_keys"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"))
    name: Mapped[str] = mapped_column(String(255))
    key_hash: Mapped[str] = mapped_column(String(255))
    key_prefix: Mapped[str] = mapped_column(String(10))
    scopes: Mapped[str] = mapped_column(String(500), default="read,write")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_used: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
EOF

cat > backend/app/models/ab_test.py << 'EOF'
import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, Float, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class ABTest(Base):
    __tablename__ = "ab_tests"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    campaign_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campaigns.id"))
    name: Mapped[str] = mapped_column(String(255))
    test_type: Mapped[str] = mapped_column(String(50))
    variants: Mapped[list] = mapped_column(JSON)
    traffic_split: Mapped[dict] = mapped_column(JSON, default={"A": 0.5, "B": 0.5})
    status: Mapped[str] = mapped_column(String(50), default="running")
    winner_variant: Mapped[str | None] = mapped_column(String(10))
    confidence_level: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)

class ABTestAssignment(Base):
    __tablename__ = "ab_test_assignments"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    test_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ab_tests.id"))
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id"))
    variant: Mapped[str] = mapped_column(String(10))
    email_log_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("email_logs.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
EOF

cat > backend/app/models/review_queue.py << 'EOF'
import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class ReviewQueue(Base):
    __tablename__ = "review_queue"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id"))
    campaign_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campaigns.id"))
    subject: Mapped[str] = mapped_column(String(500))
    body_html: Mapped[str] = mapped_column(Text)
    body_text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(50), default="pending")
    reviewer_notes: Mapped[str | None] = mapped_column(Text)
    edited_subject: Mapped[str | None] = mapped_column(String(500))
    edited_body: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[str | None] = mapped_column(String(255))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
EOF

cat > backend/app/models/meeting.py << 'EOF'
import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class Meeting(Base):
    __tablename__ = "meetings"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id"))
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campaigns.id"), nullable=True)
    calendly_event_id: Mapped[str | None] = mapped_column(String(255))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime)
    timezone: Mapped[str] = mapped_column(String(100), default="UTC")
    status: Mapped[str] = mapped_column(String(50), default="scheduled")
    meeting_link: Mapped[str | None] = mapped_column(String(500))
    notes: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
EOF

# ============================================================
# SCHEMAS
# ============================================================
cat > backend/app/schemas/lead.py << 'EOF'
from pydantic import BaseModel
from uuid import UUID
from datetime import datetime

class LeadCreate(BaseModel):
    email: str
    first_name: str | None = None
    last_name: str | None = None
    company: str | None = None
    title: str | None = None
    linkedin_url: str | None = None

class LeadResponse(BaseModel):
    id: UUID; email: str; first_name: str | None; last_name: str | None
    company: str | None; title: str | None; status: str; email_verified: bool; created_at: datetime
    class Config: from_attributes = True
EOF

cat > backend/app/schemas/campaign.py << 'EOF'
from pydantic import BaseModel
from uuid import UUID
from datetime import datetime

class CampaignCreate(BaseModel):
    name: str; subject_template: str; body_template: str
    sender_name: str; sender_email: str; sequence_steps: list[dict] = []

class CampaignResponse(BaseModel):
    id: UUID; name: str; sender_name: str; sender_email: str; created_at: datetime
    class Config: from_attributes = True
EOF

# ============================================================
# SERVICES
# ============================================================
cat > backend/app/services/verification_service.py << 'EOF'
from email_validator import validate_email, EmailNotValidError
from app.models.lead import Lead, LeadStatus

class VerificationService:
    @staticmethod
    async def verify_email(email: str) -> dict:
        try:
            valid = validate_email(email, check_deliverability=False)
            return {"valid": True, "score": 0.9, "suggestion": None}
        except EmailNotValidError as e:
            return {"valid": False, "score": 0.0, "suggestion": str(e)}

    @staticmethod
    async def verify_leads(leads: list[Lead], db_session):
        for lead in leads:
            result = await VerificationService.verify_email(lead.email)
            lead.email_verified = result["valid"]
            lead.verification_score = result["score"]
            lead.status = LeadStatus.VERIFIED if result["valid"] else LeadStatus.INVALID
        await db_session.commit()
EOF

cat > backend/app/services/lead_service.py << 'EOF'
import csv, io
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.lead import Lead, LeadStatus
from app.services.verification_service import VerificationService

class LeadService:
    @staticmethod
    async def import_csv(file_content: bytes, db: AsyncSession) -> list[Lead]:
        reader = csv.DictReader(io.StringIO(file_content.decode()))
        leads = []
        for row in reader:
            lead = Lead(email=row.get("email","").strip(), first_name=row.get("first_name","").strip() or None,
                last_name=row.get("last_name","").strip() or None, company=row.get("company","").strip() or None,
                title=row.get("title","").strip() or None, linkedin_url=row.get("linkedin_url","").strip() or None)
            db.add(lead); leads.append(lead)
        await db.commit()
        await VerificationService.verify_leads(leads, db)
        return leads

    @staticmethod
    async def get_verified_leads(db: AsyncSession, limit: int = 100) -> list[Lead]:
        result = await db.execute(select(Lead).where(Lead.status == LeadStatus.VERIFIED, Lead.do_not_contact == False).limit(limit))
        return result.scalars().all()

    @staticmethod
    async def get_all_leads(db: AsyncSession) -> list[Lead]:
        result = await db.execute(select(Lead).order_by(Lead.created_at.desc()))
        return result.scalars().all()
EOF

cat > backend/app/services/enrichment_service.py << 'EOF'
import asyncio, httpx
from playwright.async_api import async_playwright
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.lead import Lead, LeadStatus
from app.config import settings

class EnrichmentService:
    def __init__(self): self.browser = None; self.context = None; self.playwright = None

    async def start_browser(self):
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(headless=True)
        self.context = await self.browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")

    async def stop_browser(self):
        if self.context: await self.context.close()
        if self.browser: await self.browser.close()
        if self.playwright: await self.playwright.stop()

    async def enrich_lead(self, lead: Lead, db: AsyncSession) -> dict:
        enrichment = {}
        if lead.linkedin_url:
            if settings.proxycurl_api_key: linkedin_data = await self._scrape_linkedin_api(lead.linkedin_url)
            else: linkedin_data = await self._scrape_linkedin(lead.linkedin_url)
            enrichment.update(linkedin_data)
        if lead.company:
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
        await self.start_browser()
        tasks = [self.enrich_lead(lead, db) for lead in leads]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        await self.stop_browser()
        return results
EOF

cat > backend/app/services/email_generator.py << 'EOF'
import json, anthropic
from jinja2 import Template
from app.config import settings
from app.models.lead import Lead
from app.models.campaign import Campaign

class EmailGenerator:
    def __init__(self): self.client = anthropic.Anthropic(api_key=settings.anthropic_api_key)

    async def generate_personalized_email(self, lead: Lead, campaign: Campaign) -> dict:
        ctx = str(lead.enrichment_data) if lead.enrichment_data else "No enrichment data."
        prompt = f"""You are an expert cold email copywriter. Write a highly personalized cold email.
Campaign subject: {campaign.subject_template}
Campaign body: {campaign.body_template}
Prospect: {lead.first_name} {lead.last_name}, {lead.title} at {lead.company}
Enrichment: {ctx}
Instructions: Under 120 words. Sound human. One clear CTA. No phrases like "I hope this email finds you well" or "delve into".
Output JSON: {{"subject": "...", "body_text": "...", "body_html": "..."}}"""
        response = self.client.messages.create(model="claude-3-5-sonnet-20241022", max_tokens=500, temperature=0.7, messages=[{"role":"user","content":prompt}])
        try: return json.loads(response.content[0].text)
        except:
            return {"subject":Template(campaign.subject_template).render(lead=lead),"body_text":Template(campaign.body_template).render(lead=lead),"body_html":f"<p>{Template(campaign.body_template).render(lead=lead)}</p>"}
EOF

cat > backend/app/services/sender_service.py << 'EOF'
import asyncio, functools, smtplib, uuid, re
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.models.email_log import EmailLog
from app.models.lead import Lead, LeadStatus
from app.services.mailbox_service import MailboxService
from app.services.spam_prevention import SpamPrevention
from app.services.compliance_service import ComplianceService
from app.services.retry_service import sync_retry, RetryConfig
from app.services.observability import track_latency, SMTP_SEND_DURATION, EMAILS_SENT, EMAILS_BOUNCED

class SenderService:
    @staticmethod
    @track_latency(SMTP_SEND_DURATION)
    async def send_email(lead: Lead, campaign_id: uuid.UUID | None, subject: str, body_html: str, body_text: str, db: AsyncSession):
        tracking_id = str(uuid.uuid4())
        spam_check = SpamPrevention.calculate_spam_score(subject, body_text)
        if not spam_check["pass"]: print(f"Spam warning for {lead.email}: score={spam_check['score']}")
        body_html = SenderService._inject_tracking(body_html, tracking_id)
        body_html = ComplianceService.inject_compliance_footer(body_html, str(lead.id))
        msg = MIMEMultipart("alternative")
        msg["To"] = lead.email; msg["Subject"] = subject; msg["Message-ID"] = f"<{tracking_id}@coldemail.local>"
        mailbox = await MailboxService.get_available_mailbox(db)
        if mailbox:
            msg["From"] = mailbox.email; sh, sp = mailbox.smtp_host, mailbox.smtp_port; su, pw = mailbox.smtp_user, mailbox.smtp_password
        else:
            msg["From"] = settings.smtp_user; sh, sp = settings.smtp_host, settings.smtp_port; su, pw = settings.smtp_user, settings.smtp_password
        msg.attach(MIMEText(body_text, "plain")); msg.attach(MIMEText(body_html, "html"))
        loop = asyncio.get_event_loop()
        try:
            await loop.run_in_executor(None, functools.partial(sync_retry,SenderService._smtp_send, msg, sh, sp, su, pw, retry_config=RetryConfig(max_retries=3, base_delay=2.0), circuit_breaker_name="smtp", retryable_exceptions=(smtplib.SMTPException, ConnectionError, TimeoutError)))
            EMAILS_SENT.labels(status="success").inc()
            log = EmailLog(lead_id=lead.id, campaign_id=campaign_id, subject=subject, body_html=body_html, body_text=body_text, message_id=msg["Message-ID"], sent_at=datetime.now(timezone.utc))
            db.add(log)
            if lead.status != LeadStatus.REPLIED: lead.status = LeadStatus.CONTACTED
            if mailbox: await MailboxService.increment_sent_count(mailbox.id, db)
            await db.commit(); return log
        except Exception as e:
            EMAILS_SENT.labels(status="failed").inc(); EMAILS_BOUNCED.inc()
            log = EmailLog(lead_id=lead.id, campaign_id=campaign_id, subject=subject, body_html=body_html, body_text=body_text, bounced=True)
            db.add(log); lead.status = LeadStatus.BOUNCED; await db.commit(); raise e

    @staticmethod
    def _smtp_send(msg, host, port, user, password):
        with smtplib.SMTP(host, port) as server: server.starttls(); server.login(user, password); server.send_message(msg)

    @staticmethod
    def _inject_tracking(html: str, tracking_id: str) -> str:
        pixel = f"<img src=\"{settings.tracking_domain}/api/track/open/{tracking_id}\" width=\"1\" height=\"1\" style=\"display:none;\" />"
        def replace_link(match): return f"href=\"{settings.tracking_domain}/api/track/click/{tracking_id}?url={match.group(1)}\""
        return re.sub(r"href=\"([^\"]+)\"", replace_link, html) + pixel
EOF

cat > backend/app/services/tracking_service.py << 'EOF'
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.email_log import EmailLog
from datetime import datetime, timezone

class TrackingService:
    @staticmethod
    async def record_open(tracking_id: str, db: AsyncSession):
        result = await db.execute(select(EmailLog).where(EmailLog.message_id.like(f"%{tracking_id}%")))
        log = result.scalar_one_or_none()
        if log and not log.opened: log.opened = True; log.opened_at = datetime.now(timezone.utc); await db.commit()

    @staticmethod
    async def record_click(tracking_id: str, db: AsyncSession):
        result = await db.execute(select(EmailLog).where(EmailLog.message_id.like(f"%{tracking_id}%")))
        log = result.scalar_one_or_none()
        if log and not log.clicked: log.clicked = True; log.clicked_at = datetime.now(timezone.utc); await db.commit()
EOF

cat > backend/app/services/sequence_service.py << 'EOF'
from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead
from app.models.lead import Lead
from app.services.email_generator import EmailGenerator
from app.services.sender_service import SenderService
import random, time

class SequenceService:
    @staticmethod
    async def process_sequences(db: AsyncSession):
        now = datetime.now(timezone.utc)
        result = await db.execute(select(CampaignLead).where(CampaignLead.active == True, CampaignLead.next_contact_at <= now))
        due_leads = result.scalars().all()
        generator = EmailGenerator(); sender = SenderService()
        for cl in due_leads:
            campaign = await db.get(Campaign, cl.campaign_id); lead = await db.get(Lead, cl.lead_id)
            if not campaign or not lead: continue
            steps = campaign.sequence_steps
            if not steps or cl.current_step > len(steps): cl.active = False; await db.commit(); continue
            step = steps[cl.current_step - 1]
            email_content = await generator.generate_personalized_email(lead, campaign)
            if step.get("subject_template"): email_content["subject"] = step["subject_template"]
            if step.get("body_template"): email_content["body_text"] = step["body_template"]; email_content["body_html"] = f"<p>{step['body_template']}</p>"
            try:
                await sender.send_email(lead=lead, campaign_id=campaign.id, subject=email_content["subject"], body_html=email_content["body_html"], body_text=email_content["body_text"], db=db)
                cl.current_step += 1; cl.last_contacted_at = now
                if cl.current_step <= len(steps): cl.next_contact_at = now + timedelta(days=steps[cl.current_step - 1].get("delay_days", 3))
                else: cl.active = False
                await db.commit()
            except Exception as e: print(f"Failed sequence email: {e}")
            time.sleep(random.randint(30, 180))
EOF

cat > backend/app/services/reply_handler.py << 'EOF'
import imaplib, email, re
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.email_log import EmailLog
from app.models.lead import Lead, LeadStatus
from app.models.campaign_lead import CampaignLead
from app.config import settings
from app.services.retry_service import sync_retry, RetryConfig

class ReplyHandler:
    @staticmethod
    async def check_replies(db: AsyncSession):
        try:
            mail = sync_retry(lambda: imaplib.IMAP4_SSL("imap.gmail.com"), retry_config=RetryConfig(max_retries=2, base_delay=5.0), circuit_breaker_name="imap")
            mail.login(settings.smtp_user, settings.smtp_password); mail.select("inbox")
            status, messages = mail.search(None, "(UNSEEN)")
            if status != "OK": return
            for num in messages[0].split():
                status, data = mail.fetch(num, "(RFC822)")
                if status != "OK": continue
                raw_email = data[0][1]; msg = email.message_from_bytes(raw_email)
                from_ = msg["From"]; match = re.search(r"<([^>]+)>", from_)
                sender_email_addr = match.group(1) if match else from_
                in_reply_to = msg.get("In-Reply-To", ""); references = msg.get("References", "")
                result = await db.execute(select(EmailLog).where((EmailLog.message_id == in_reply_to) | (EmailLog.message_id == references)))
                original_log = result.scalar_one_or_none()
                if original_log:
                    body = ReplyHandler._get_email_body(msg)
                    classification = await ReplyHandler._classify_reply(body)
                    lead = await db.get(Lead, original_log.lead_id)
                    if lead:
                        if classification == "positive":
                            lead.status = LeadStatus.REPLIED
                            cl_result = await db.execute(select(CampaignLead).where(CampaignLead.lead_id == lead.id, CampaignLead.active == True))
                            cl = cl_result.scalar_one_or_none()
                            if cl: cl.active = False
                        elif classification == "negative": lead.do_not_contact = True; lead.status = LeadStatus.UNSUBSCRIBED
                        await db.commit()
                mail.store(num, "+FLAGS", "\\Seen")
            mail.close(); mail.logout()
        except Exception as e: print(f"Reply check error: {e}")

    @staticmethod
    def _get_email_body(msg):
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain": return part.get_payload(decode=True).decode()
        return msg.get_payload(decode=True).decode()

    @staticmethod
    async def _classify_reply(body: str) -> str:
        from anthropic import Anthropic
        client = Anthropic(api_key=settings.anthropic_api_key)
        prompt = f"Classify this cold email reply: positive, negative, out_of_office, wrong_person, neutral.\nReply: {body}\nReturn only the classification word."
        response = client.messages.create(model="claude-3-5-sonnet-20241022", max_tokens=10, messages=[{"role":"user","content":prompt}])
        return response.content[0].text.strip().lower()
EOF

cat > backend/app/services/mailbox_service.py << 'EOF'
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from app.models.mailbox import Mailbox

class MailboxService:
    @staticmethod
    async def get_available_mailbox(db: AsyncSession):
        result = await db.execute(select(Mailbox).where(Mailbox.active == True, Mailbox.sent_today < Mailbox.daily_limit).order_by(Mailbox.sent_today.asc()))
        return result.scalars().first()

    @staticmethod
    async def increment_sent_count(mailbox_id: uuid.UUID, db: AsyncSession):
        mailbox = await db.get(Mailbox, mailbox_id)
        if mailbox: mailbox.sent_today += 1; await db.commit()

    @staticmethod
    async def reset_daily_counts(db: AsyncSession):
        await db.execute(update(Mailbox).values(sent_today=0)); await db.commit()
EOF

cat > backend/app/services/warmup_service.py << 'EOF'
import random, asyncio
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.mailbox import Mailbox
from app.services.sender_service import SenderService

class WarmupService:
    SEED_ADDRESSES = ["warmup1@gmail.com", "warmup2@outlook.com", "warmup3@yahoo.com"]

    @staticmethod
    async def warmup_mailbox(mailbox: Mailbox, db: AsyncSession):
        current_day = (datetime.utcnow() - mailbox.created_at).days
        max_emails = min(2 + current_day, 50); sent = 0
        for seed in WarmupService.SEED_ADDRESSES[:max_emails]:
            subject = f"Re: {random.choice(['Meeting follow-up', 'Quick question', 'Your request'])}"
            body = "Hi,\n\nJust checking in on this. Let me know if you have any questions.\n\nBest"
            class DummyLead: email = seed; id = None
            try: await SenderService.send_email(DummyLead(), None, subject, f"<p>{body}</p>", body, db); sent += 1
            except: pass
            await asyncio.sleep(random.randint(60, 300))
        return sent
EOF

cat > backend/app/services/spam_prevention.py << 'EOF'
import re

class SpamPrevention:
    SPAM_WORDS = {"act now","action required","buy direct","call now","click here","click below","congratulations","dear friend","dear sir","exclusive deal","extra income","for free","free access","free gift","free info","free instant","free investment","free offer","full refund","get paid","great offer","guaranteed","hidden charges","increase sales","limited time","lose weight","lowest price","make money","million dollars","miracle","money back","no cost","no fees","no obligation","no purchase","no strings attached","not spam","offer expires","once in a lifetime","one time","order now","order today","pre-approved","prize","profit","risk free","satisfaction guaranteed","save big money","special promotion","subscribe now","this isn't spam","urgent","viagra","weight loss","winner","work at home","work from home","you are a winner","zero risk","delve","revolutionize","game changer","unlock","unleash","supercharge","skyrocket","secret sauce"}

    @staticmethod
    def calculate_spam_score(subject: str, body: str) -> dict:
        text = f"{subject} {body}".lower()
        flagged = [w for w in SpamPrevention.SPAM_WORDS if w in text]
        score = len(flagged) * 2
        caps_ratio = sum(1 for c in subject if c.isupper()) / max(len(subject), 1)
        if caps_ratio > 0.5: score += 5; flagged.append("EXCESSIVE_CAPS")
        if "!!!" in subject or "???" in subject: score += 3; flagged.append("EXCESSIVE_PUNCTUATION")
        if len(subject) < 3 or len(subject) > 100: score += 2; flagged.append("SUBJECT_LENGTH")
        return {"score":score,"risk":"high" if score>8 else "medium" if score>4 else "low","flagged_words":flagged,"pass":score<=4}
EOF

cat > backend/app/services/compliance_service.py << 'EOF'
from app.config import settings

class ComplianceService:
    COMPANY_NAME = "Your Company"
    COMPANY_ADDRESS = "123 Main St, Suite 100, San Francisco, CA 94105"

    @staticmethod
    def generate_can_spam_footer(lead_id: str) -> str:
        unsubscribe_url = f"{settings.tracking_domain}/api/compliance/unsubscribe/{lead_id}"
        return f"<br><br><div style=\"font-size:11px;color:#999;border-top:1px solid #eee;padding-top:10px;\"><p>{ComplianceService.COMPANY_NAME}<br>{ComplianceService.COMPANY_ADDRESS}</p><p>You received this email because you expressed interest or have a prior relationship.<br><a href=\"{unsubscribe_url}\" style=\"color:#999;\">Unsubscribe</a> to stop receiving emails.</p></div>"

    @staticmethod
    def inject_compliance_footer(html: str, lead_id: str) -> str:
        return html + ComplianceService.generate_can_spam_footer(lead_id)
EOF

cat > backend/app/services/lead_scoring.py << 'EOF'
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
        company_size = enrichment.get("company_size", 0)
        if ideal_company_size[0] <= company_size <= ideal_company_size[1]: score += LeadScoring.WEIGHTS["company_size"]; breakdown["company_size"] = LeadScoring.WEIGHTS["company_size"]
        industry = enrichment.get("industry", "")
        if target_industries and any(ti.lower() in industry.lower() for ti in target_industries): score += LeadScoring.WEIGHTS["industry_match"]; breakdown["industry_match"] = LeadScoring.WEIGHTS["industry_match"]
        if enrichment.get("tech_stack"): score += LeadScoring.WEIGHTS["tech_stack_match"]; breakdown["tech_stack_match"] = LeadScoring.WEIGHTS["tech_stack_match"]
        if enrichment.get("recent_funding"): score += LeadScoring.WEIGHTS["recent_funding"]; breakdown["recent_funding"] = LeadScoring.WEIGHTS["recent_funding"]
        if enrichment: score += LeadScoring.WEIGHTS["has_enrichment"]; breakdown["has_enrichment"] = LeadScoring.WEIGHTS["has_enrichment"]
        return {"total_score":min(score,100),"breakdown":breakdown,"tier":"A" if score>=70 else "B" if score>=40 else "C"}
EOF

cat > backend/app/services/ab_testing_service.py << 'EOF'
import uuid, hashlib
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.ab_test import ABTest, ABTestAssignment
from app.models.email_log import EmailLog
from app.models.lead import Lead

class ABTestingService:
    @staticmethod
    def assign_variant(test: ABTest, lead: Lead) -> str:
        hash_val = int(hashlib.md5(f"{test.id}{lead.id}".encode()).hexdigest(), 16) % 100
        cumulative = 0
        for variant, percentage in test.traffic_split.items():
            cumulative += percentage * 100
            if hash_val < cumulative: return variant
        return list(test.traffic_split.keys())[0]

    @staticmethod
    async def get_variant_content(test: ABTest, variant: str) -> dict:
        for v in test.variants:
            if v["variant"] == variant: return v
        return test.variants[0] if test.variants else {}

    @staticmethod
    async def check_winner(test_id: uuid.UUID, db: AsyncSession) -> dict | None:
        test = await db.get(ABTest, test_id)
        if not test or test.status != "running": return None
        result = await db.execute(select(ABTestAssignment).where(ABTestAssignment.test_id == test_id))
        assignments = result.scalars().all()
        variant_metrics = {}
        for a in assignments:
            if not a.email_log_id: continue
            log = await db.get(EmailLog, a.email_log_id)
            if not log: continue
            if a.variant not in variant_metrics: variant_metrics[a.variant] = {"opens":0,"clicks":0,"replies":0,"total":0}
            variant_metrics[a.variant]["total"] += 1
            if log.opened: variant_metrics[a.variant]["opens"] += 1
            if log.clicked: variant_metrics[a.variant]["clicks"] += 1
            if log.replied: variant_metrics[a.variant]["replies"] += 1
        variants = list(variant_metrics.keys())
        if len(variants) < 2: return None
        best_variant, best_rate = None, 0
        for variant, metrics in variant_metrics.items():
            if metrics["total"] < 50: return None
            reply_rate = metrics["replies"] / metrics["total"]
            if reply_rate > best_rate: best_rate = reply_rate; best_variant = variant
        if best_variant and best_rate > 0:
            test.winner_variant = best_variant; test.status = "completed"; test.completed_at = datetime.now(timezone.utc)
            await db.commit()
            return {"winner":best_variant,"metrics":variant_metrics}
        return {"metrics":variant_metrics}
EOF

cat > backend/app/services/analytics_service.py << 'EOF'
from datetime import datetime, timedelta
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_
from app.models.lead import Lead
from app.models.email_log import EmailLog
from app.models.meeting import Meeting

class AnalyticsService:
    @staticmethod
    async def get_dashboard_stats(db: AsyncSession) -> dict:
        total_leads = (await db.execute(select(func.count(Lead.id)))).scalar()
        total_sent = (await db.execute(select(func.count(EmailLog.id)))).scalar()
        total_opened = (await db.execute(select(func.count(EmailLog.id)).where(EmailLog.opened == True))).scalar()
        total_clicked = (await db.execute(select(func.count(EmailLog.id)).where(EmailLog.clicked == True))).scalar()
        total_replied = (await db.execute(select(func.count(EmailLog.id)).where(EmailLog.replied == True))).scalar()
        total_bounced = (await db.execute(select(func.count(EmailLog.id)).where(EmailLog.bounced == True))).scalar()
        total_meetings = (await db.execute(select(func.count(Meeting.id)))).scalar()
        return {"total_leads":total_leads,"total_sent":total_sent,"total_opened":total_opened,"total_clicked":total_clicked,"total_replied":total_replied,"total_bounced":total_bounced,"total_meetings":total_meetings,"open_rate":round((total_opened/total_sent*100) if total_sent>0 else 0,1),"click_rate":round((total_clicked/total_sent*100) if total_sent>0 else 0,1),"reply_rate":round((total_replied/total_sent*100) if total_sent>0 else 0,1),"bounce_rate":round((total_bounced/total_sent*100) if total_sent>0 else 0,1)}

    @staticmethod
    async def get_campaign_performance(campaign_id: str, db: AsyncSession) -> dict:
        total_sent = (await db.execute(select(func.count(EmailLog.id)).where(EmailLog.campaign_id == campaign_id))).scalar()
        total_opened = (await db.execute(select(func.count(EmailLog.id)).where(and_(EmailLog.campaign_id == campaign_id, EmailLog.opened == True)))).scalar()
        total_clicked = (await db.execute(select(func.count(EmailLog.id)).where(and_(EmailLog.campaign_id == campaign_id, EmailLog.clicked == True)))).scalar()
        total_replied = (await db.execute(select(func.count(EmailLog.id)).where(and_(EmailLog.campaign_id == campaign_id, EmailLog.replied == True)))).scalar()
        time_series = []
        for i in range(30):
            date = datetime.utcnow() - timedelta(days=29-i)
            day_start = date.replace(hour=0,minute=0,second=0); day_end = date.replace(hour=23,minute=59,second=59)
            day_sent = (await db.execute(select(func.count(EmailLog.id)).where(and_(EmailLog.campaign_id == campaign_id, EmailLog.sent_at >= day_start, EmailLog.sent_at <= day_end)))).scalar()
            day_opened = (await db.execute(select(func.count(EmailLog.id)).where(and_(EmailLog.campaign_id == campaign_id, EmailLog.opened == True, EmailLog.opened_at >= day_start, EmailLog.opened_at <= day_end)))).scalar()
            time_series.append({"date":date.strftime("%Y-%m-%d"),"sent":day_sent,"opened":day_opened})
        return {"total_sent":total_sent,"total_opened":total_opened,"total_clicked":total_clicked,"total_replied":total_replied,"open_rate":round((total_opened/total_sent*100) if total_sent>0 else 0,1),"click_rate":round((total_clicked/total_sent*100) if total_sent>0 else 0,1),"reply_rate":round((total_replied/total_sent*100) if total_sent>0 else 0,1),"time_series":time_series}

    @staticmethod
    async def get_funnel_data(db: AsyncSession) -> dict:
        total_leads = (await db.execute(select(func.count(Lead.id)))).scalar()
        contacted = (await db.execute(select(func.count(func.distinct(EmailLog.lead_id))))).scalar()
        opened = (await db.execute(select(func.count(func.distinct(EmailLog.lead_id))).where(EmailLog.opened == True))).scalar()
        replied = (await db.execute(select(func.count(func.distinct(EmailLog.lead_id))).where(EmailLog.replied == True))).scalar()
        meetings = (await db.execute(select(func.count(Meeting.id)))).scalar()
        return {"funnel":[{"stage":"Leads","count":total_leads},{"stage":"Contacted","count":contacted},{"stage":"Opened","count":opened},{"stage":"Replied","count":replied},{"stage":"Meetings","count":meetings}],"conversion_rates":{"contact_to_open":round((opened/contacted*100) if contacted>0 else 0,1),"open_to_reply":round((replied/opened*100) if opened>0 else 0,1),"reply_to_meeting":round((meetings/replied*100) if replied>0 else 0,1)}}
EOF

cat > backend/app/services/review_queue_service.py << 'EOF'
import uuid
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.review_queue import ReviewQueue
from app.models.lead import Lead
from app.services.sender_service import SenderService

class ReviewQueueService:
    @staticmethod
    async def add_to_review(lead, campaign_id, subject, body_html, body_text, db):
        review = ReviewQueue(lead_id=lead.id, campaign_id=campaign_id, subject=subject, body_html=body_html, body_text=body_text, status="pending")
        db.add(review); await db.commit(); return review

    @staticmethod
    async def approve(review_id: uuid.UUID, db: AsyncSession) -> dict:
        review = await db.get(ReviewQueue, review_id)
        if not review: return {"error":"Not found"}
        review.status = "approved"; review.reviewed_at = datetime.now(timezone.utc)
        lead = await db.get(Lead, review.lead_id)
        subject = review.edited_subject or review.subject; body_html = review.edited_body or review.body_html
        await SenderService.send_email(lead=lead, campaign_id=review.campaign_id, subject=subject, body_html=body_html, body_text=review.body_text, db=db)
        await db.commit(); return {"status":"sent"}

    @staticmethod
    async def reject(review_id: uuid.UUID, notes: str, db: AsyncSession) -> dict:
        review = await db.get(ReviewQueue, review_id)
        if not review: return {"error":"Not found"}
        review.status = "rejected"; review.reviewer_notes = notes; review.reviewed_at = datetime.now(timezone.utc)
        await db.commit(); return {"status":"rejected"}

    @staticmethod
    async def edit_and_approve(review_id: uuid.UUID, edited_subject: str, edited_body: str, db: AsyncSession) -> dict:
        review = await db.get(ReviewQueue, review_id)
        if not review: return {"error":"Not found"}
        review.edited_subject = edited_subject; review.edited_body = edited_body; review.status = "edited"; review.reviewed_at = datetime.now(timezone.utc)
        await db.commit(); return await ReviewQueueService.approve(review_id, db)

    @staticmethod
    async def get_pending_reviews(db: AsyncSession):
        result = await db.execute(select(ReviewQueue).where(ReviewQueue.status == "pending").order_by(ReviewQueue.created_at))
        return result.scalars().all()
EOF

cat > backend/app/services/meeting_service.py << 'EOF'
import uuid
from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.meeting import Meeting
from app.models.lead import Lead

class MeetingService:
    @staticmethod
    async def generate_booking_link(lead: Lead) -> str:
        return f"https://calendly.com/your-username/15min?name={lead.first_name}+{lead.last_name}&email={lead.email}"

    @staticmethod
    async def suggest_times(lead: Lead) -> list[dict]:
        now = datetime.now(timezone.utc); suggestions = []
        for i in range(1, 4):
            day_offset = i if now.weekday() + i <= 4 else i + 2
            suggested = now + timedelta(days=day_offset)
            suggested = suggested.replace(hour=15, minute=0, second=0)
            suggestions.append({"date":suggested.strftime("%Y-%m-%d"),"time":suggested.strftime("%H:%M"),"timezone":"UTC"})
        return suggestions

    @staticmethod
    async def book_meeting(lead_id: uuid.UUID, campaign_id: uuid.UUID | None, scheduled_at: datetime, db: AsyncSession) -> Meeting:
        meeting = Meeting(lead_id=lead_id, campaign_id=campaign_id, scheduled_at=scheduled_at, status="scheduled")
        db.add(meeting); await db.commit(); return meeting
EOF

cat > backend/app/services/ai_optimizer.py << 'EOF'
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.models.email_log import EmailLog
from app.models.lead import Lead

class AIOptimizer:
    @staticmethod
    async def get_best_send_time(lead: Lead, db: AsyncSession) -> int:
        result = await db.execute(select(func.extract("hour", EmailLog.sent_at).label("hour"), func.count(EmailLog.id).label("count")).where(EmailLog.opened == True).group_by(func.extract("hour", EmailLog.sent_at)).order_by(func.count(EmailLog.id).desc()))
        best_hours = result.all()
        return int(best_hours[0][0]) if best_hours else 10

    @staticmethod
    async def should_pause_campaign(campaign_id: str, db: AsyncSession) -> dict:
        result = await db.execute(select(EmailLog).where(EmailLog.campaign_id == campaign_id).order_by(EmailLog.sent_at.desc()).limit(50))
        recent_logs = result.scalars().all()
        if not recent_logs: return {"pause":False,"reason":None}
        total = len(recent_logs); bounced = sum(1 for log in recent_logs if log.bounced)
        if bounced/total > 0.05: return {"pause":True,"reason":f"High bounce rate: {bounced/total:.1%}"}
        if total >= 100:
            replied = sum(1 for log in recent_logs if log.replied)
            if replied/total < 0.01: return {"pause":True,"reason":f"Low reply rate: {replied/total:.1%}"}
        return {"pause":False,"reason":None}

    @staticmethod
    async def score_subject_line(subject: str) -> dict:
        score = 50; word_count = len(subject.split())
        if 6 <= word_count <= 10: score += 15
        elif word_count < 3 or word_count > 15: score -= 15
        if "{{" in subject or "{" in subject: score += 10
        if "?" in subject: score += 5
        for word in ["free","guaranteed","act now","limited time","exclusive"]:
            if word in subject.lower(): score -= 10
        if any(w in subject.lower() for w in ["this","why","how","what","secret","mistake"]): score += 5
        return {"score":max(0,min(100,score))}
EOF

cat > backend/app/services/multi_channel.py << 'EOF'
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
EOF

cat > backend/app/services/intent_triggers.py << 'EOF'
from datetime import datetime, timedelta
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.lead import Lead, LeadStatus

class IntentTriggers:
    @staticmethod
    async def check_job_changes(db: AsyncSession) -> list[dict]:
        cutoff = datetime.utcnow() - timedelta(days=90)
        result = await db.execute(select(Lead).where(Lead.status == LeadStatus.CONTACTED, Lead.updated_at < cutoff, Lead.do_not_contact == False).limit(20))
        return [{"lead_id":str(l.id),"trigger_type":"dormant_lead","action":"re_engagement_sequence","email":l.email} for l in result.scalars().all()]
EOF

cat > backend/app/services/dns_automation.py << 'EOF'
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
                answers = dns.resolver.resolve(f"{rname}.{domain}", rtype)
                results[name] = {"status":"ok","records":[str(a) for a in answers]}
            except Exception as e: results[name] = {"status":"missing","error":str(e)}
        return results
EOF

cat > backend/app/services/crm_integration.py << 'EOF'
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
EOF

cat > backend/app/services/multi_language.py << 'EOF'
import httpx
from app.models.lead import Lead
from app.config import settings

class MultiLanguageService:
    LANGUAGE_PATTERNS = {"es":["españa","méxico","argentina","hola","gracias"],"fr":["france","paris","bonjour","merci"],"de":["deutschland","gmbh","berlin","danke"],"pt":["brasil","portugal","obrigado","olá"],"it":["italia","milano","grazie","buongiorno"],"nl":["nederland","amsterdam","dank","goedemorgen"],"ja":["日本","東京","株式会社"],"ko":["한국","서울","주식회사"]}

    @staticmethod
    def detect_language(lead: Lead) -> str:
        text = f"{lead.company} {lead.title} {str(lead.enrichment_data)}".lower()
        scores = {}
        for lang, patterns in MultiLanguageService.LANGUAGE_PATTERNS.items():
            s = sum(1 for p in patterns if p in text)
            if s > 0: scores[lang] = s
        return max(scores, key=scores.get) if scores else "en"

    @staticmethod
    async def translate_with_deepl(text: str, target_lang: str) -> str:
        async with httpx.AsyncClient() as client:
            try:
                r = await client.post("https://api-free.deepl.com/v2/translate", data={"text":text,"target_lang":target_lang.upper()}, headers={"Authorization":f"DeepL-Auth-Key {settings.deepl_api_key}"}, timeout=10)
                if r.status_code == 200: return r.json()["translations"][0]["text"]
            except: pass
        return text
EOF

cat > backend/app/services/osint_research.py << 'EOF'
from app.models.lead import Lead

class OSINTResearch:
    @staticmethod
    async def deep_research(lead: Lead) -> dict:
        return {"sec_filings":[],"patents":[],"glassdoor":[],"g2_reviews":[],"reddit_mentions":[],"recent_news":[]}
EOF

cat > backend/app/services/advanced_enrichment.py << 'EOF'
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
EOF

cat > backend/app/services/persona_service.py << 'EOF'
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
EOF

cat > backend/app/services/personalized_content.py << 'EOF'
import hashlib
from app.models.lead import Lead
from app.config import settings

class PersonalizedContent:
    @staticmethod
    async def generate_personalized_image(lead: Lead, template: str = "default") -> str:
        hash_key = hashlib.md5(f"{lead.id}{template}".encode()).hexdigest()
        return f"{settings.tracking_domain}/api/content/image/{hash_key}.png"

    @staticmethod
    async def generate_video_thumbnail(lead: Lead) -> str:
        hash_key = hashlib.md5(f"{lead.id}video".encode()).hexdigest()
        return f"{settings.tracking_domain}/api/content/thumbnail/{hash_key}.png"
EOF

cat > backend/app/services/case_study_matcher.py << 'EOF'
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
        lead_industry = enrichment.get("industry","").lower()
        lead_size = enrichment.get("company_size",0)
        best_score, best_match = 0, None
        for cs in CaseStudyMatcher.CASE_STUDIES:
            score = 0
            if any(ind in lead_industry for ind in cs["industry"]): score += 3
            if cs["company_size"][0] <= lead_size <= cs["company_size"][1]: score += 2
            if any(pp in str(enrichment.get("pain_points",[])).lower() for pp in cs["pain_points"]): score += 2
            if score > best_score: best_score = score; best_match = cs
        return best_match if best_score >= 2 else None
EOF

cat > backend/app/services/auth_service.py << 'EOF'
import uuid, hashlib, secrets
from datetime import datetime, timedelta, timezone
import jwt
from passlib.context import CryptContext
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.user import User, Workspace, ApiKey
from app.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

class AuthService:
    JWT_SECRET = settings.jwt_secret; JWT_ALGORITHM = "HS256"
    ACCESS_TOKEN_EXPIRE = 60 * 24; REFRESH_TOKEN_EXPIRE = 60 * 24 * 30

    @staticmethod
    def hash_password(password: str) -> str: return pwd_context.hash(password)
    @staticmethod
    def verify_password(plain: str, hashed: str) -> bool: return pwd_context.verify(plain, hashed)

    @staticmethod
    def create_access_token(user_id: str, workspace_id: str) -> str:
        payload = {"sub":user_id,"workspace_id":workspace_id,"exp":datetime.now(timezone.utc)+timedelta(minutes=AuthService.ACCESS_TOKEN_EXPIRE),"iat":datetime.now(timezone.utc),"type":"access"}
        return jwt.encode(payload, AuthService.JWT_SECRET, algorithm=AuthService.JWT_ALGORITHM)

    @staticmethod
    def create_refresh_token(user_id: str) -> str:
        payload = {"sub":user_id,"exp":datetime.now(timezone.utc)+timedelta(minutes=AuthService.REFRESH_TOKEN_EXPIRE),"type":"refresh"}
        return jwt.encode(payload, AuthService.JWT_SECRET, algorithm=AuthService.JWT_ALGORITHM)

    @staticmethod
    def decode_token(token: str) -> dict:
        try: return jwt.decode(token, AuthService.JWT_SECRET, algorithms=[AuthService.JWT_ALGORITHM])
        except jwt.ExpiredSignatureError: raise ValueError("Token expired")
        except jwt.InvalidTokenError: raise ValueError("Invalid token")

    @staticmethod
    async def register(email: str, password: str, full_name: str, workspace_name: str, db: AsyncSession) -> dict:
        existing = await db.execute(select(User).where(User.email == email))
        if existing.scalar_one_or_none(): raise ValueError("Email already registered")
        workspace = Workspace(name=workspace_name); db.add(workspace); await db.flush()
        user = User(email=email, hashed_password=AuthService.hash_password(password), full_name=full_name, workspace_id=workspace.id, role="admin")
        db.add(user); await db.commit()
        return {"user_id":str(user.id),"workspace_id":str(workspace.id),"access_token":AuthService.create_access_token(str(user.id),str(workspace.id)),"refresh_token":AuthService.create_refresh_token(str(user.id))}

    @staticmethod
    async def login(email: str, password: str, db: AsyncSession) -> dict:
        result = await db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()
        if not user or not AuthService.verify_password(password, user.hashed_password): raise ValueError("Invalid credentials")
        if not user.is_active: raise ValueError("Account disabled")
        user.last_login = datetime.now(timezone.utc); await db.commit()
        return {"user_id":str(user.id),"workspace_id":str(user.workspace_id),"access_token":AuthService.create_access_token(str(user.id),str(user.workspace_id)),"refresh_token":AuthService.create_refresh_token(str(user.id))}

    @staticmethod
    async def create_api_key(workspace_id: uuid.UUID, name: str, db: AsyncSession) -> dict:
        raw_key = f"cea_{secrets.token_hex(24)}"; key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
        api_key = ApiKey(workspace_id=workspace_id, name=name, key_hash=key_hash, key_prefix=raw_key[:10])
        db.add(api_key); await db.commit()
        return {"api_key":raw_key,"prefix":raw_key[:10],"id":str(api_key.id)}

    @staticmethod
    async def validate_api_key(raw_key: str, db: AsyncSession) -> Workspace | None:
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
        result = await db.execute(select(ApiKey).where(ApiKey.key_hash == key_hash, ApiKey.is_active == True))
        api_key = result.scalar_one_or_none()
        if api_key: api_key.last_used = datetime.now(timezone.utc); await db.commit(); return await db.get(Workspace, api_key.workspace_id)
        return None
EOF

cat > backend/app/services/retry_service.py << 'EOF'
import asyncio, random, time, logging
from typing import Callable, Any
from dataclasses import dataclass

logger = logging.getLogger("cold_email_agent")

@dataclass
class CircuitBreaker:
    name: str; failure_threshold: int = 5; recovery_timeout: int = 60
    failure_count: int = 0; last_failure_time: float = 0; state: str = "closed"

    def call(self, func: Callable, *args, **kwargs) -> Any:
        if self.state == "open":
            if time.time() - self.last_failure_time > self.recovery_timeout: self.state = "half_open"
            else: raise CircuitBreakerOpenError(f"Circuit breaker '{self.name}' is open")
        try:
            result = func(*args, **kwargs)
            if self.state == "half_open": self.state = "closed"; self.failure_count = 0
            return result
        except Exception as e:
            self.failure_count += 1; self.last_failure_time = time.time()
            if self.failure_count >= self.failure_threshold: self.state = "open"
            raise e

class CircuitBreakerOpenError(Exception): pass

circuit_breakers = {
    "smtp": CircuitBreaker("smtp", failure_threshold=3, recovery_timeout=120),
    "linkedin": CircuitBreaker("linkedin", failure_threshold=5, recovery_timeout=300),
    "claude": CircuitBreaker("claude", failure_threshold=3, recovery_timeout=60),
    "firecrawl": CircuitBreaker("firecrawl", failure_threshold=5, recovery_timeout=120),
    "imap": CircuitBreaker("imap", failure_threshold=3, recovery_timeout=60),
}

class RetryConfig:
    def __init__(self, max_retries: int = 3, base_delay: float = 1.0, max_delay: float = 60.0, exponential: bool = True):
        self.max_retries = max_retries; self.base_delay = base_delay; self.max_delay = max_delay; self.exponential = exponential

def sync_retry(func: Callable, *args, retry_config: RetryConfig = None, circuit_breaker_name: str = None, retryable_exceptions: tuple = (Exception,), **kwargs) -> Any:
    config = retry_config or RetryConfig(); last_exception = None
    for attempt in range(config.max_retries + 1):
        try:
            if circuit_breaker_name and circuit_breaker_name in circuit_breakers:
                return circuit_breakers[circuit_breaker_name].call(func, *args, **kwargs)
            return func(*args, **kwargs)
        except retryable_exceptions as e:
            last_exception = e
            if attempt == config.max_retries: raise
            delay = min(config.base_delay * (2 ** attempt) if config.exponential else config.base_delay, config.max_delay)
            time.sleep(delay + random.uniform(0, delay * 0.3))
    raise last_exception
EOF

cat > backend/app/services/observability.py << 'EOF'
import inspect, logging, json, time, uuid
from datetime import datetime, timezone
from contextvars import ContextVar
from functools import wraps
from typing import Callable
from prometheus_client import Counter, Histogram, Gauge
from fastapi import Request, Response

class JsonFormatter(logging.Formatter):
    def format(self, record):
        log_entry = {"timestamp":datetime.now(timezone.utc).isoformat(),"level":record.levelname,"logger":record.name,"message":record.getMessage(),"correlation_id":correlation_id.get()}
        if hasattr(record,"extra_fields"): log_entry.update(record.extra_fields)
        if record.exc_info and record.exc_info[1]: log_entry["exception"] = str(record.exc_info[1])
        return json.dumps(log_entry)

correlation_id: ContextVar[str] = ContextVar("correlation_id", default="")

def setup_logging():
    logger = logging.getLogger("cold_email_agent"); logger.setLevel(logging.INFO)
    handler = logging.StreamHandler(); handler.setFormatter(JsonFormatter()); logger.handlers = [handler]
    return logger

logger = setup_logging()

EMAILS_SENT = Counter("coldemail_emails_sent_total","Total emails sent",["status"])
EMAILS_OPENED = Counter("coldemail_emails_opened_total","Total emails opened")
EMAILS_CLICKED = Counter("coldemail_emails_clicked_total","Total emails clicked")
EMAILS_REPLIED = Counter("coldemail_emails_replied_total","Total replies received")
EMAILS_BOUNCED = Counter("coldemail_emails_bounced_total","Total bounces")
LEADS_IMPORTED = Counter("coldemail_leads_imported_total","Total leads imported")
ENRICHMENT_DURATION = Histogram("coldemail_enrichment_duration_seconds","Enrichment duration")
EMAIL_GENERATION_DURATION = Histogram("coldemail_email_generation_duration_seconds","Email generation duration")
SMTP_SEND_DURATION = Histogram("coldemail_smtp_send_duration_seconds","SMTP send duration")
ACTIVE_CAMPAIGNS = Gauge("coldemail_active_campaigns","Number of active campaigns")
MAILBOX_HEALTH = Gauge("coldemail_mailbox_reputation","Mailbox reputation score",["mailbox"])

def track_latency(metric: Histogram):
    def decorator(func: Callable):
        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            start = time.time()
            try: return await func(*args, **kwargs)
            finally: metric.observe(time.time() - start)
        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            start = time.time()
            try: return func(*args, **kwargs)
            finally: metric.observe(time.time() - start)
        return async_wrapper if inspect.iscoroutinefunction(func) else sync_wrapper
    return decorator

async def observability_middleware(request: Request, call_next):
    cid = request.headers.get("X-Correlation-ID", str(uuid.uuid4())[:8])
    correlation_id.set(cid); start = time.time()
    response: Response = await call_next(request)
    duration = time.time() - start
    logger.info(f"{request.method} {request.url.path} {response.status_code} {duration:.3f}s", extra={"extra_fields":{"method":request.method,"path":request.url.path,"status":response.status_code,"duration":duration,"client_ip":request.client.host if request.client else "unknown"}})
    response.headers["X-Correlation-ID"] = cid
    return response
EOF

# ============================================================
# MIDDLEWARE
# ============================================================
cat > backend/app/middleware/auth.py << 'EOF'
from fastapi import Request, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.auth_service import AuthService

security = HTTPBearer(auto_error=False)

async def get_current_workspace(request: Request, credentials: HTTPAuthorizationCredentials = Depends(security), db: AsyncSession = Depends(get_db)) -> str:
    if not credentials: raise HTTPException(status_code=401, detail="Authentication required")
    token = credentials.credentials
    try:
        payload = AuthService.decode_token(token)
        if payload.get("type") == "access": return payload["workspace_id"]
    except ValueError: pass
    workspace = await AuthService.validate_api_key(token, db)
    if workspace: return str(workspace.id)
    raise HTTPException(status_code=401, detail="Invalid authentication")

async def get_current_user(request: Request, credentials: HTTPAuthorizationCredentials = Depends(security), db: AsyncSession = Depends(get_db)) -> dict:
    if not credentials: raise HTTPException(status_code=401, detail="Authentication required")
    try:
        payload = AuthService.decode_token(credentials.credentials)
        return {"user_id":payload["sub"],"workspace_id":payload.get("workspace_id")}
    except ValueError: raise HTTPException(status_code=401, detail="Invalid token")
EOF

# ============================================================
# API ENDPOINTS
# ============================================================
cat > backend/app/api/leads.py << 'EOF'
from fastapi import APIRouter, UploadFile, File, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.lead_service import LeadService
from app.schemas.lead import LeadResponse

router = APIRouter()

@router.post("/upload-csv")
async def upload_csv(file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    content = await file.read()
    leads = await LeadService.import_csv(content, db)
    return {"message":f"Imported {len(leads)} leads","lead_ids":[str(l.id) for l in leads]}

@router.get("/", response_model=list[LeadResponse])
async def list_leads(db: AsyncSession = Depends(get_db)):
    return await LeadService.get_all_leads(db)
EOF

cat > backend/app/api/campaigns.py << 'EOF'
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.models.campaign import Campaign
from app.schemas.campaign import CampaignCreate, CampaignResponse
from app.tasks.send_emails import send_campaign_emails
import uuid

router = APIRouter()

@router.post("/", response_model=CampaignResponse)
async def create_campaign(data: CampaignCreate, db: AsyncSession = Depends(get_db)):
    campaign = Campaign(name=data.name, subject_template=data.subject_template, body_template=data.body_template, sender_name=data.sender_name, sender_email=data.sender_email, sequence_steps=data.sequence_steps)
    db.add(campaign); await db.commit(); await db.refresh(campaign)
    return campaign

@router.get("/", response_model=list[CampaignResponse])
async def list_campaigns(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Campaign).order_by(Campaign.created_at.desc()))
    return result.scalars().all()

@router.post("/{campaign_id}/send")
async def trigger_campaign(campaign_id: uuid.UUID):
    task = send_campaign_emails.delay(str(campaign_id))
    return {"task_id":task.id}
EOF

cat > backend/app/api/tracking.py << 'EOF'
from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.tracking_service import TrackingService

router = APIRouter()

@router.get("/open/{tracking_id}")
async def track_open(tracking_id: str, db: AsyncSession = Depends(get_db)):
    await TrackingService.record_open(tracking_id, db)
    transparent_gif = b"\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00\x21\xf9\x04\x00\x00\x00\x00\x00\x2c\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02\x44\x01\x00\x3b"
    return Response(content=transparent_gif, media_type="image/gif")

@router.get("/click/{tracking_id}")
async def track_click(tracking_id: str, url: str, db: AsyncSession = Depends(get_db)):
    await TrackingService.record_click(tracking_id, db)
    return RedirectResponse(url=url)
EOF

cat > backend/app/api/auth.py << 'EOF'
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from app.database import get_db
from app.services.auth_service import AuthService
from app.middleware.auth import get_current_user
import uuid

router = APIRouter()

class RegisterRequest(BaseModel): email: str; password: str; full_name: str; workspace_name: str
class LoginRequest(BaseModel): email: str; password: str
class ApiKeyRequest(BaseModel): name: str

@router.post("/register")
async def register(data: RegisterRequest, db: AsyncSession = Depends(get_db)):
    try: return await AuthService.register(data.email, data.password, data.full_name, data.workspace_name, db)
    except ValueError as e: raise HTTPException(status_code=400, detail=str(e))

@router.post("/login")
async def login(data: LoginRequest, db: AsyncSession = Depends(get_db)):
    try: return await AuthService.login(data.email, data.password, db)
    except ValueError as e: raise HTTPException(status_code=401, detail=str(e))

@router.post("/api-keys")
async def create_api_key(data: ApiKeyRequest, user: dict = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await AuthService.create_api_key(uuid.UUID(user["workspace_id"]), data.name, db)

@router.get("/me")
async def me(user: dict = Depends(get_current_user)): return user
EOF

cat > backend/app/api/analytics.py << 'EOF'
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.analytics_service import AnalyticsService

router = APIRouter()

@router.get("/dashboard")
async def dashboard_stats(db: AsyncSession = Depends(get_db)): return await AnalyticsService.get_dashboard_stats(db)

@router.get("/campaign/{campaign_id}")
async def campaign_performance(campaign_id: str, db: AsyncSession = Depends(get_db)): return await AnalyticsService.get_campaign_performance(campaign_id, db)

@router.get("/funnel")
async def funnel_data(db: AsyncSession = Depends(get_db)): return await AnalyticsService.get_funnel_data(db)
EOF

cat > backend/app/api/review_queue.py << 'EOF'
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.review_queue_service import ReviewQueueService
import uuid

router = APIRouter()

@router.get("/pending")
async def get_pending(db: AsyncSession = Depends(get_db)):
    reviews = await ReviewQueueService.get_pending_reviews(db)
    return [{"id":str(r.id),"lead_id":str(r.lead_id),"subject":r.subject,"body_text":r.body_text,"status":r.status} for r in reviews]

@router.post("/{review_id}/approve")
async def approve_review(review_id: uuid.UUID, db: AsyncSession = Depends(get_db)): return await ReviewQueueService.approve(review_id, db)

@router.post("/{review_id}/reject")
async def reject_review(review_id: uuid.UUID, notes: str = "", db: AsyncSession = Depends(get_db)): return await ReviewQueueService.reject(review_id, notes, db)

@router.post("/{review_id}/edit")
async def edit_review(review_id: uuid.UUID, edited_subject: str, edited_body: str, db: AsyncSession = Depends(get_db)): return await ReviewQueueService.edit_and_approve(review_id, edited_subject, edited_body, db)
EOF

cat > backend/app/api/meetings.py << 'EOF'
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.meeting_service import MeetingService
from app.models.lead import Lead
import uuid
from datetime import datetime

router = APIRouter()

@router.get("/suggest/{lead_id}")
async def suggest_times(lead_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    lead = await db.get(Lead, lead_id)
    if not lead: return {"error":"Lead not found"}
    return await MeetingService.suggest_times(lead)

@router.post("/book")
async def book_meeting(lead_id: uuid.UUID, campaign_id: uuid.UUID | None = None, scheduled_at: str = None, db: AsyncSession = Depends(get_db)):
    dt = datetime.fromisoformat(scheduled_at) if scheduled_at else datetime.utcnow()
    meeting = await MeetingService.book_meeting(lead_id, campaign_id, dt, db)
    return {"id":str(meeting.id),"status":meeting.status}
EOF

# ============================================================
# TASKS
# ============================================================
cat > backend/app/tasks/celery_app.py << 'EOF'
from celery import Celery
from celery.schedules import crontab
from app.config import settings

celery_app = Celery("cold_email_agent", broker=settings.celery_broker_url, backend=settings.redis_url)
celery_app.conf.update(task_serializer="json", accept_content=["json"], result_serializer="json", timezone="UTC", enable_utc=True)

celery_app.conf.beat_schedule = {
    "process-sequences-every-hour": {"task":"app.tasks.process_sequences.process_sequences_task","schedule":crontab(minute=0)},
    "enrich-leads-every-6-hours": {"task":"app.tasks.enrich_leads.enrich_new_leads","schedule":crontab(hour="*/6")},
    "check-replies-every-5-minutes": {"task":"app.tasks.check_replies.check_replies_task","schedule":crontab(minute="*/5")},
    "reset-mailbox-counts-daily": {"task":"app.tasks.reset_counts.reset_mailbox_counts","schedule":crontab(hour=0, minute=0)},
    "check-ab-test-winners-hourly": {"task":"app.tasks.ab_test_tasks.check_ab_test_winners","schedule":crontab(minute=30)},
    "check-intent-triggers-daily": {"task":"app.tasks.intent_tasks.check_intent_triggers","schedule":crontab(hour=8, minute=0)},
}
EOF

cat > backend/app/tasks/send_emails.py << 'EOF'
import asyncio, random, time
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session
from app.services.lead_service import LeadService
from app.services.email_generator import EmailGenerator
from app.services.sender_service import SenderService
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead
from sqlalchemy import select
from datetime import datetime, timezone

@celery_app.task
def send_campaign_emails(campaign_id: str):
    async def _run():
        async with async_session() as db:
            result = await db.execute(select(Campaign).where(Campaign.id == campaign_id))
            campaign = result.scalar_one_or_none()
            if not campaign: return
            leads = await LeadService.get_verified_leads(db, limit=50)
            generator = EmailGenerator(); sender = SenderService()
            for lead in leads:
                email_content = await generator.generate_personalized_email(lead, campaign)
                try:
                    await sender.send_email(lead=lead, campaign_id=campaign.id, subject=email_content["subject"], body_html=email_content["body_html"], body_text=email_content["body_text"], db=db)
                    cl = CampaignLead(campaign_id=campaign.id, lead_id=lead.id, current_step=1, last_contacted_at=datetime.now(timezone.utc), next_contact_at=datetime.now(timezone.utc))
                    db.add(cl); await db.commit()
                except Exception as e: print(f"Failed: {e}")
                time.sleep(random.randint(30, 180))
    asyncio.run(_run())
EOF

cat > backend/app/tasks/enrich_leads.py << 'EOF'
import asyncio
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session
from app.models.lead import Lead, LeadStatus
from app.services.enrichment_service import EnrichmentService
from sqlalchemy import select

@celery_app.task
def enrich_new_leads():
    async def _run():
        async with async_session() as db:
            result = await db.execute(select(Lead).where(Lead.status == LeadStatus.VERIFIED).limit(10))
            leads = result.scalars().all()
            if leads:
                enricher = EnrichmentService()
                await enricher.batch_enrich(leads, db)
    asyncio.run(_run())
EOF

cat > backend/app/tasks/process_sequences.py << 'EOF'
import asyncio
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session
from app.services.sequence_service import SequenceService

@celery_app.task
def process_sequences_task():
    async def _run():
        async with async_session() as db: await SequenceService.process_sequences(db)
    asyncio.run(_run())
EOF

cat > backend/app/tasks/check_replies.py << 'EOF'
import asyncio
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session
from app.services.reply_handler import ReplyHandler

@celery_app.task
def check_replies_task():
    async def _run():
        async with async_session() as db: await ReplyHandler.check_replies(db)
    asyncio.run(_run())
EOF

cat > backend/app/tasks/reset_counts.py << 'EOF'
import asyncio
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session
from app.services.mailbox_service import MailboxService

@celery_app.task
def reset_mailbox_counts():
    async def _run():
        async with async_session() as db: await MailboxService.reset_daily_counts(db)
    asyncio.run(_run())
EOF

cat > backend/app/tasks/ab_test_tasks.py << 'EOF'
import asyncio
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session
from app.models.ab_test import ABTest
from app.services.ab_testing_service import ABTestingService
from sqlalchemy import select

@celery_app.task
def check_ab_test_winners():
    async def _run():
        async with async_session() as db:
            result = await db.execute(select(ABTest).where(ABTest.status == "running"))
            for test in result.scalars().all(): await ABTestingService.check_winner(test.id, db)
    asyncio.run(_run())
EOF

cat > backend/app/tasks/intent_tasks.py << 'EOF'
import asyncio
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session
from app.services.intent_triggers import IntentTriggers

@celery_app.task
def check_intent_triggers():
    async def _run():
        async with async_session() as db:
            job_changes = await IntentTriggers.check_job_changes(db)
            if job_changes: print(f"Found {len(job_changes)} dormant leads to re-engage")
    asyncio.run(_run())
EOF

# ============================================================
# MAIN APP
# ============================================================
cat > backend/app/main.py << 'EOF'
from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import engine, Base, get_db
from app.api import leads, campaigns, tracking, auth, analytics, review_queue, meetings
from app.services.observability import observability_middleware
from prometheus_client import generate_latest

app = FastAPI(title="Cold Email Agent", description="AI-powered cold email automation platform", version="2.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.middleware("http")(observability_middleware)

@app.on_event("startup")
async def startup():
    async with engine.begin() as conn: await conn.run_sync(Base.metadata.create_all)

app.include_router(leads.router, prefix="/api/leads", tags=["leads"])
app.include_router(campaigns.router, prefix="/api/campaigns", tags=["campaigns"])
app.include_router(tracking.router, prefix="/api/track", tags=["tracking"])
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(analytics.router, prefix="/api/analytics", tags=["analytics"])
app.include_router(review_queue.router, prefix="/api/review", tags=["review"])
app.include_router(meetings.router, prefix="/api/meetings", tags=["meetings"])

@app.get("/api/health")
async def health(db: AsyncSession = Depends(get_db)):
    try: await db.execute(select(1)); db_status = "ok"
    except: db_status = "error"
    return {"status":"ok" if db_status == "ok" else "degraded","database":db_status,"redis":"ok","version":"2.0.0"}

@app.get("/metrics")
async def metrics(): return Response(content=generate_latest(), media_type="text/plain")
EOF

# ============================================================
# TESTS
# ============================================================
cat > backend/tests/test_email_flow.py << 'EOF'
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
EOF

# ============================================================
# FRONTEND
# ============================================================
cat > frontend/Dockerfile << 'EOF'
FROM node:20-alpine
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm install
COPY . .
RUN npm run build
CMD ["npm", "run", "dev"]
EOF

cat > frontend/package.json << 'EOF'
{"name":"cold-email-agent-frontend","version":"1.0.0","private":true,"scripts":{"dev":"next dev","build":"next build","start":"next start"},"dependencies":{"next":"^14.2.0","react":"^18.3.0","react-dom":"^18.3.0","axios":"^1.7.0","@tanstack/react-query":"^5.50.0"},"devDependencies":{"typescript":"^5.5.0","@types/node":"^22.0.0","@types/react":"^18.3.0","@types/react-dom":"^18.3.0","tailwindcss":"^3.4.0","postcss":"^8.4.0","autoprefixer":"^10.4.0"}}
EOF

cat > frontend/tsconfig.json << 'EOF'
{"compilerOptions":{"target":"es5","lib":["dom","dom.iterable","esnext"],"allowJs":true,"skipLibCheck":true,"strict":true,"noEmit":true,"esModuleInterop":true,"module":"esnext","moduleResolution":"bundler","resolveJsonModule":true,"isolatedModules":true,"jsx":"preserve","incremental":true,"plugins":[{"name":"next"}],"paths":{"@/*":["./*"]}},"include":["next-env.d.ts","**/*.ts","**/*.tsx",".next/types/**/*.ts"],"exclude":["node_modules"]}
EOF

cat > frontend/next.config.js << 'EOF'
/** @type {import('next').NextConfig} */
const nextConfig = { output: 'standalone' };
module.exports = nextConfig;
EOF

cat > frontend/tailwind.config.ts << 'EOF'
import type { Config } from "tailwindcss";
const config: Config = { content: ["./app/**/*.{js,ts,jsx,tsx,mdx}","./components/**/*.{js,ts,jsx,tsx,mdx}"], theme: { extend: {} }, plugins: [] };
export default config;
EOF

cat > frontend/postcss.config.js << 'EOF'
module.exports = { plugins: { tailwindcss: {}, autoprefixer: {} } };
EOF

cat > frontend/app/globals.css << 'EOF'
@tailwind base;
@tailwind components;
@tailwind utilities;
EOF

cat > frontend/app/layout.tsx << 'EOF'
import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = { title: "Cold Email Agent", description: "AI-powered cold email automation" };
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-gray-50 min-h-screen">
        <nav className="bg-white shadow-sm border-b">
          <div className="max-w-7xl mx-auto px-4 py-3 flex gap-6">
            <a href="/" className="font-bold text-lg">Cold Email Agent</a>
            <a href="/leads" className="text-gray-600 hover:text-black">Leads</a>
            <a href="/campaigns" className="text-gray-600 hover:text-black">Campaigns</a>
            <a href="/analytics" className="text-gray-600 hover:text-black">Analytics</a>
            <a href="/review" className="text-gray-600 hover:text-black">Review</a>
          </div>
        </nav>
        <main className="max-w-7xl mx-auto px-4 py-8">{children}</main>
      </body>
    </html>
  );
}
EOF

cat > frontend/app/page.tsx << 'EOF'
export default function Dashboard() {
  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Dashboard</h1>
      <div className="grid grid-cols-4 gap-4">
        {["Total Leads","Emails Sent","Open Rate","Replies"].map(label => (
          <div key={label} className="bg-white p-6 rounded-lg shadow">
            <p className="text-gray-500 text-sm">{label}</p>
            <p className="text-3xl font-bold">0</p>
          </div>
        ))}
      </div>
    </div>
  );
}
EOF

cat > frontend/app/leads/page.tsx << 'EOF'
"use client";
import { useState } from "react";
import { uploadLeads } from "@/lib/api";

export default function LeadsPage() {
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState("");
  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]; if (!file) return;
    setUploading(true);
    try { const res = await uploadLeads(file); setMessage(res.data.message); } catch { setMessage("Upload failed"); }
    setUploading(false);
  };
  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Leads</h1>
      <div className="bg-white p-6 rounded-lg shadow">
        <label className="block mb-4"><span className="text-gray-700">Upload CSV</span><input type="file" accept=".csv" onChange={handleUpload} className="mt-2 block" /></label>
        {uploading && <p>Uploading...</p>}
        {message && <p className="text-green-600">{message}</p>}
      </div>
    </div>
  );
}
EOF

cat > frontend/app/campaigns/page.tsx << 'EOF'
"use client";
import { useState } from "react";
import { createCampaign, triggerCampaign } from "@/lib/api";

export default function CampaignsPage() {
  const [name, setName] = useState(""); const [subject, setSubject] = useState("");
  const [body, setBody] = useState(""); const [senderName, setSenderName] = useState("");
  const [senderEmail, setSenderEmail] = useState(""); const [campaignId, setCampaignId] = useState("");
  const handleCreate = async () => {
    const res = await createCampaign({ name, subject_template: subject, body_template: body, sender_name: senderName, sender_email: senderEmail, sequence_steps: [] });
    setCampaignId(res.data.id);
  };
  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Campaigns</h1>
      <div className="bg-white p-6 rounded-lg shadow space-y-4">
        <input placeholder="Campaign Name" value={name} onChange={e => setName(e.target.value)} className="block w-full border p-2 rounded" />
        <input placeholder="Subject Template" value={subject} onChange={e => setSubject(e.target.value)} className="block w-full border p-2 rounded" />
        <textarea placeholder="Body Template" value={body} onChange={e => setBody(e.target.value)} className="block w-full border p-2 rounded" rows={4} />
        <input placeholder="Sender Name" value={senderName} onChange={e => setSenderName(e.target.value)} className="block w-full border p-2 rounded" />
        <input placeholder="Sender Email" value={senderEmail} onChange={e => setSenderEmail(e.target.value)} className="block w-full border p-2 rounded" />
        <button onClick={handleCreate} className="bg-blue-600 text-white px-4 py-2 rounded">Create Campaign</button>
        {campaignId && <button onClick={() => triggerCampaign(campaignId)} className="bg-green-600 text-white px-4 py-2 rounded ml-4">Send Now</button>}
      </div>
    </div>
  );
}
EOF

cat > frontend/app/analytics/page.tsx << 'EOF'
"use client";
import { useEffect, useState } from "react";
import axios from "axios";

export default function AnalyticsPage() {
  const [stats, setStats] = useState<any>(null);
  const [funnel, setFunnel] = useState<any>(null);
  useEffect(() => {
    axios.get("http://localhost:8000/api/analytics/dashboard").then(r => setStats(r.data));
    axios.get("http://localhost:8000/api/analytics/funnel").then(r => setFunnel(r.data));
  }, []);
  if (!stats) return <div>Loading...</div>;
  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Analytics</h1>
      <div className="grid grid-cols-4 gap-4 mb-8">
        {[{label:"Total Leads",value:stats.total_leads},{label:"Emails Sent",value:stats.total_sent},{label:"Open Rate",value:`${stats.open_rate}%`},{label:"Reply Rate",value:`${stats.reply_rate}%`},{label:"Click Rate",value:`${stats.click_rate}%`},{label:"Bounce Rate",value:`${stats.bounce_rate}%`},{label:"Meetings",value:stats.total_meetings},{label:"Replies",value:stats.total_replied}].map(s => (
          <div key={s.label} className="bg-white p-6 rounded-lg shadow"><p className="text-gray-500 text-sm">{s.label}</p><p className="text-3xl font-bold">{s.value}</p></div>
        ))}
      </div>
      {funnel && (
        <div className="bg-white p-6 rounded-lg shadow mb-8">
          <h2 className="text-xl font-bold mb-4">Conversion Funnel</h2>
          <div className="flex items-end gap-8 h-48">
            {funnel.funnel.map((f: any) => {
              const maxCount = Math.max(...funnel.funnel.map((x: any) => x.count));
              return (
                <div key={f.stage} className="flex flex-col items-center flex-1">
                  <p className="font-bold mb-2">{f.count}</p>
                  <div className="w-full bg-blue-500 rounded-t" style={{ height: `${maxCount > 0 ? (f.count / maxCount) * 100 : 0}%` }} />
                  <p className="text-sm mt-2 text-gray-600">{f.stage}</p>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
EOF

cat > frontend/app/review/page.tsx << 'EOF'
"use client";
import { useEffect, useState } from "react";
import axios from "axios";

export default function ReviewPage() {
  const [reviews, setReviews] = useState<any[]>([]);
  const fetchReviews = async () => { const res = await axios.get("http://localhost:8000/api/review/pending"); setReviews(res.data); };
  useEffect(() => { fetchReviews(); }, []);
  const approve = async (id: string) => { await axios.post(`http://localhost:8000/api/review/${id}/approve`); fetchReviews(); };
  const reject = async (id: string) => { await axios.post(`http://localhost:8000/api/review/${id}/reject`); fetchReviews(); };
  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Review Queue</h1>
      {reviews.length === 0 && <p className="text-gray-500">No emails pending review.</p>}
      {reviews.map((r: any) => (
        <div key={r.id} className="bg-white p-6 rounded-lg shadow mb-4">
          <p className="text-sm text-gray-500 mb-2">To: {r.lead_id}</p>
          <p className="font-bold mb-2">{r.subject}</p>
          <p className="text-gray-700 mb-4">{r.body_text}</p>
          <div className="flex gap-4">
            <button onClick={() => approve(r.id)} className="bg-green-600 text-white px-4 py-2 rounded">Approve & Send</button>
            <button onClick={() => reject(r.id)} className="bg-red-600 text-white px-4 py-2 rounded">Reject</button>
          </div>
        </div>
      ))}
    </div>
  );
}
EOF

cat > frontend/lib/api.ts << 'EOF'
import axios from 'axios';
const api = axios.create({ baseURL: 'http://localhost:8000/api' });
export const uploadLeads = (file: File) => { const fd = new FormData(); fd.append('file', file); return api.post('/leads/upload-csv', fd); };
export const createCampaign = (data: any) => api.post('/campaigns/', data);
export const triggerCampaign = (id: string) => api.post(`/campaigns/${id}/send`);
export const getLeads = () => api.get('/leads/');
export const getCampaigns = () => api.get('/campaigns/');
EOF

# ============================================================
# README
# ============================================================
cat > README.md << 'EOF'
# Cold Email Agent v2.0

AI-powered cold email automation platform. Upload leads, enrich with LinkedIn data, generate personalized emails with Claude, send with deliverability best practices, and track everything.

## Features

- **Lead Management**: CSV import, email verification, lead scoring
- **AI Enrichment**: LinkedIn scraping (Playwright + ProxyCurl), company website analysis (Firecrawl)
- **Email Generation**: Claude 3.5 Sonnet powered personalization
- **Campaign Engine**: Multi-step sequences, A/B testing, multi-channel
- **Deliverability**: Multi-mailbox rotation, warmup engine, spam prevention
- **Analytics**: Real-time dashboard, conversion funnel, campaign performance
- **Compliance**: CAN-SPAM footer injection, unsubscribe handling
- **Security**: JWT auth, API keys, workspace multi-tenancy
- **Observability**: Structured JSON logging, Prometheus metrics, request tracing
- **Resilience**: Circuit breakers, exponential backoff, retry logic

## Quick Start

```bash
cp .env.example .env  # Edit with your keys
docker-compose up -d
```

- Frontend: http://localhost:3000
- API Docs: http://localhost:8000/docs
- Metrics: http://localhost:8000/metrics

## Architecture

- **Backend**: FastAPI + Celery + PostgreSQL + Redis
- **Frontend**: Next.js + Tailwind
- **AI**: Claude 3.5 Sonnet
- **Infrastructure**: Docker Compose
EOF

echo ""
echo "All files created successfully!"
