import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Integer, Boolean, DateTime, Float, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class Mailbox(Base):
    __tablename__ = "mailboxes"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    smtp_host: Mapped[str] = mapped_column(String(255))
    smtp_port: Mapped[int] = mapped_column(Integer, default=587)
    smtp_user: Mapped[str] = mapped_column(String(255))
    smtp_password: Mapped[str] = mapped_column(String(255))
    imap_host: Mapped[str] = mapped_column(String(255))
    imap_port: Mapped[int] = mapped_column(Integer, default=993, server_default="993")
    daily_limit: Mapped[int] = mapped_column(Integer, default=50)
    sent_today: Mapped[int] = mapped_column(Integer, default=0)
    reputation_score: Mapped[float] = mapped_column(Float, default=100.0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Warmup: while on, the daily allowance follows a ramp that starts small and grows each day.
    warmup_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    warmup_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when the health check stops the warmup (for example too many bounces). Cleared by a person.
    warmup_paused_reason: Mapped[str | None] = mapped_column(String(255))
    # Share of the daily allowance this mailbox may use, 0.25 to 1.0. Lowered by the health check.
    throttle: Mapped[float] = mapped_column(Float, default=1.0, server_default="1")
    health_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
