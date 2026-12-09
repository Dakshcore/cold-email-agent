import asyncio, imaplib, smtplib, uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.database import get_db
from app.middleware.auth import workspace_id
from app.models.mailbox import Mailbox
from app.services.deliverability_service import DeliverabilityService
from app.services.mailbox_service import MailboxService
from app.services.warmup_service import WarmupService
from app.services import review_policy

router = APIRouter()

class MailboxIn(BaseModel):
    email: EmailStr
    smtp_host: str = Field(min_length=1, max_length=255)
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_user: str = Field(min_length=1, max_length=255)
    smtp_password: str = Field(min_length=1, max_length=255)
    imap_host: str = Field(min_length=1, max_length=255)
    imap_port: int = Field(default=993, ge=1, le=65535)
    daily_limit: int = Field(default=50, ge=1, le=500)
    warmup_enabled: bool = True

class MailboxPatch(BaseModel):
    daily_limit: int | None = Field(default=None, ge=1, le=500)
    active: bool | None = None
    warmup_enabled: bool | None = None
    # Send true to start a paused warmup again once the cause has been dealt with.
    resume_warmup: bool = False

def view(m: Mailbox, now: datetime | None = None) -> dict:
    """A mailbox as the dashboard sees it. The password never leaves the server."""
    now = now or datetime.now(timezone.utc)
    return {"id": str(m.id), "email": m.email, "smtp_host": m.smtp_host, "smtp_port": m.smtp_port, "imap_host": m.imap_host, "imap_port": m.imap_port,
            "active": m.active, "daily_limit": m.daily_limit, "todays_limit": MailboxService.effective_limit(m, now), "sent_today": m.sent_today,
            "throttle": m.throttle, "health_score": m.reputation_score, "health_checked_at": m.health_checked_at.isoformat() if m.health_checked_at else None,
            "warmup_enabled": m.warmup_enabled, "warmup_day": MailboxService.warmup_day(m, now) + 1 if m.warmup_enabled else None,
            "warmup_target_today": WarmupService.target(m, now) if m.warmup_enabled else 0, "warmup_paused_reason": m.warmup_paused_reason}

async def own_mailbox(mailbox_id: uuid.UUID, ws: uuid.UUID, db: AsyncSession) -> Mailbox:
    m = await db.get(Mailbox, mailbox_id)
    if not m or m.workspace_id != ws: raise HTTPException(status_code=404, detail="Mailbox not found")
    return m

@router.get("/")
async def list_mailboxes(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Mailbox).where(Mailbox.workspace_id == ws).order_by(Mailbox.created_at))).scalars().all()
    return [view(m) for m in rows]

@router.get("/health")
async def mailbox_health(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Per mailbox: bounce, open and spam-folder rates over the last 7 days, the health score and the throttle."""
    rows = (await db.execute(select(Mailbox).where(Mailbox.workspace_id == ws).order_by(Mailbox.created_at))).scalars().all()
    out = []
    for m in rows:
        s = await DeliverabilityService.stats(m.email, db)
        out.append({**view(m), **s, "live_score": DeliverabilityService.score(s), "state": DeliverabilityService.decide(m.throttle, s)[2],
                    "trust": await review_policy.sender_record(m.email, db)})
    # With no mailboxes, campaigns send from the default SMTP account; its record decides auto-send then.
    default = {"email": settings.smtp_user, **await review_policy.sender_record(settings.smtp_user, db)} if settings.smtp_user and not rows else None
    return {"mailboxes": out, "default_account_trust": default, "partners_configured": len(WarmupService.seed_addresses()),
            "rules": {"max_bounce_rate": settings.max_bounce_rate, "min_open_rate": settings.min_open_rate, "warmup_start_per_day": settings.warmup_start_per_day,
                      "warmup_growth_percent": round(settings.warmup_growth * 100), "warmup_max_per_day": settings.warmup_max_per_day, "warmup_hours": settings.warmup_hours, "warmup_timezone": settings.warmup_timezone,
                      "auto_send_min_sends": settings.auto_send_min_sends, "auto_send_max_bounce_rate": settings.auto_send_max_bounce_rate}}

@router.post("/health/refresh")
async def refresh_health(ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Ask for the health figures now. The throttle itself only changes in the daily check, so
    pressing this many times cannot push a mailbox down faster."""
    return await mailbox_health(ws, db)

@router.post("/")
async def add_mailbox(data: MailboxIn, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    m = Mailbox(workspace_id=ws, **{**data.model_dump(), "email": data.email.lower()})
    m.sent_today = 0; m.reputation_score = 100.0; m.throttle = 1.0; m.active = True
    if m.warmup_enabled: m.warmup_started_at = datetime.now(timezone.utc)
    db.add(m)
    try: await db.commit()
    except IntegrityError: await db.rollback(); raise HTTPException(status_code=409, detail=f"{data.email} is already connected")
    return view(m)

@router.patch("/{mailbox_id}")
async def update_mailbox(mailbox_id: uuid.UUID, data: MailboxPatch, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    m = await own_mailbox(mailbox_id, ws, db)
    if data.daily_limit is not None: m.daily_limit = data.daily_limit
    if data.active is not None: m.active = data.active
    if data.warmup_enabled is not None and data.warmup_enabled != m.warmup_enabled:
        m.warmup_enabled = data.warmup_enabled; m.warmup_paused_reason = None
        # Turning warmup on starts the ramp from day one.
        if data.warmup_enabled: m.warmup_started_at = datetime.now(timezone.utc)
    if data.resume_warmup: m.warmup_paused_reason = None
    await db.commit(); return view(m)

@router.delete("/{mailbox_id}")
async def delete_mailbox(mailbox_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    m = await own_mailbox(mailbox_id, ws, db)
    await db.delete(m); await db.commit(); return {"deleted": str(mailbox_id)}

def _try_login(m: Mailbox) -> dict:
    out = {}
    try:
        with smtplib.SMTP(m.smtp_host, m.smtp_port, timeout=15) as server: server.starttls(); server.login(m.smtp_user, m.smtp_password)
        out["smtp"] = "ok"
    except Exception as e: out["smtp"] = f"failed: {type(e).__name__}"
    try:
        box = imaplib.IMAP4_SSL(m.imap_host, m.imap_port or 993); box.login(m.smtp_user, m.smtp_password)
        out["junk_folder"] = WarmupService._junk_folder(box); box.logout(); out["imap"] = "ok"
    except Exception as e: out["imap"] = f"failed: {type(e).__name__}"
    return out

@router.post("/{mailbox_id}/test")
async def test_mailbox(mailbox_id: uuid.UUID, ws: uuid.UUID = Depends(workspace_id), db: AsyncSession = Depends(get_db)):
    """Log in to the mailbox over SMTP and IMAP. Nothing is sent."""
    return await asyncio.to_thread(_try_login, await own_mailbox(mailbox_id, ws, db))
