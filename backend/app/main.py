from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.api import leads, campaigns, tracking, auth, analytics, review_queue, meetings, compliance, mailboxes, domains, suppressions, audit
from app.config import settings
from app.services.observability import observability_middleware
from app.services.deliverability_service import DeliverabilityService
from app.middleware.auth import get_current_workspace
from prometheus_client import generate_latest

app = FastAPI(title="Cold Email Agent", description="AI-powered cold email automation platform", version="2.0.0")
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.frontend_origin.split(",") if o.strip()], allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["Content-Disposition", "X-Chain-Ok"])
app.middleware("http")(observability_middleware)

# Tables are made by `alembic upgrade head` (run by the backend container before it starts), not at start-up.

app.include_router(leads.router, prefix="/api/leads", tags=["leads"], dependencies=[Depends(get_current_workspace)])
app.include_router(campaigns.router, prefix="/api/campaigns", tags=["campaigns"], dependencies=[Depends(get_current_workspace)])
app.include_router(tracking.router, prefix="/api/track", tags=["tracking"])
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
# Public on purpose: the person unsubscribing has no account.
app.include_router(compliance.router, prefix="/api/compliance", tags=["compliance"])
app.include_router(analytics.router, prefix="/api/analytics", tags=["analytics"], dependencies=[Depends(get_current_workspace)])
app.include_router(review_queue.router, prefix="/api/review", tags=["review"], dependencies=[Depends(get_current_workspace)])
app.include_router(meetings.router, prefix="/api/meetings", tags=["meetings"], dependencies=[Depends(get_current_workspace)])
app.include_router(mailboxes.router, prefix="/api/mailboxes", tags=["mailboxes"], dependencies=[Depends(get_current_workspace)])
app.include_router(domains.router, prefix="/api/domains", tags=["domains"], dependencies=[Depends(get_current_workspace)])
app.include_router(suppressions.router, prefix="/api/suppressions", tags=["suppressions"], dependencies=[Depends(get_current_workspace)])
app.include_router(audit.router, prefix="/api/audit", tags=["audit"], dependencies=[Depends(get_current_workspace)])

@app.get("/api/health")
async def health(db: AsyncSession = Depends(get_db)):
    try: await db.execute(select(1)); db_status = "ok"
    except: db_status = "error"
    return {"status":"ok" if db_status == "ok" else "degraded","database":db_status,"redis":"ok","version":"2.0.0"}

@app.get("/metrics")
async def metrics(_: str = Depends(get_current_workspace), db: AsyncSession = Depends(get_db)):
    await DeliverabilityService.export_gauges(db)
    return Response(content=generate_latest(), media_type="text/plain")
