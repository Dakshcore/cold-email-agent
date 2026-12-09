import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Integer, Boolean, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

def _now(): return datetime.now(timezone.utc)

class SendingDomain(Base):
    """A domain bought for outreach, with what its DNS should hold and the result of the last check."""
    __tablename__ = "sending_domains"
    __table_args__ = (UniqueConstraint("workspace_id", "domain", name="uq_sending_domains_workspace_domain"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)
    domain: Mapped[str] = mapped_column(String(255))
    primary_domain: Mapped[str] = mapped_column(String(255))
    provider: Mapped[str] = mapped_column(String(20))
    spf_include: Mapped[str | None] = mapped_column(String(255))
    dkim_selector: Mapped[str] = mapped_column(String(63))
    # The DKIM record value the mail provider shows for this domain. Only the provider can make it.
    dkim_value: Mapped[str | None] = mapped_column(String(2000))
    dmarc_rua: Mapped[str] = mapped_column(String(255))
    last_check: Mapped[dict | None] = mapped_column(JSONB)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

class WarmupEmail(Base):
    """One warmup message between two inboxes the user owns, and where it landed."""
    __tablename__ = "warmup_emails"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)
    mailbox_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mailboxes.id", ondelete="CASCADE"), index=True)
    sent_from: Mapped[str] = mapped_column(String(255), index=True)
    sent_to: Mapped[str] = mapped_column(String(255))
    message_id: Mapped[str] = mapped_column(String(500))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    # "inbox", "spam" or "missing". Empty until the receiving inbox has been looked at.
    placement: Mapped[str | None] = mapped_column(String(10))
    opened: Mapped[bool] = mapped_column(Boolean, default=False)
    replied: Mapped[bool] = mapped_column(Boolean, default=False)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

class DmarcReport(Base):
    """One DMARC aggregate report: what a mail provider saw arrive from this domain over a day."""
    __tablename__ = "dmarc_reports"
    __table_args__ = (UniqueConstraint("workspace_id", "org_name", "report_id", name="uq_dmarc_reports_workspace_org_report"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)
    domain: Mapped[str] = mapped_column(String(255), index=True)
    org_name: Mapped[str] = mapped_column(String(255))
    report_id: Mapped[str] = mapped_column(String(255))
    date_begin: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    date_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    total: Mapped[int] = mapped_column(Integer, default=0)
    passed: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    rows: Mapped[list | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
