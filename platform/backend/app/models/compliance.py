import uuid
from datetime import datetime, timezone
from sqlalchemy import String, DateTime, Boolean, BigInteger, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class Suppression(Base):
    """An address or a whole domain that must not be emailed.
    Opt-outs and bounces apply to every workspace: they all send as the same company.
    An entry a user adds by hand applies only to the workspace that added it."""
    __tablename__ = "suppressions"
    __table_args__ = (UniqueConstraint("workspace_id", "value", name="uq_suppressions_workspace_value"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # The workspace that recorded it.
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)
    # A lower-case address (someone@acme.io) or domain (acme.io). A domain also covers its subdomains.
    value: Mapped[str] = mapped_column(String(255), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # email or domain
    # unsubscribe, reply (asked to stop), bounce, manual, import
    reason: Mapped[str] = mapped_column(String(20))
    applies_to_all: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

class AuditEvent(Base):
    """One line of the consent and contact record. Rows are never changed or deleted: the database refuses
    it. Each row carries a hash of itself and of the row before it in the same workspace, so a row edited
    or removed outside the application shows up when the chain is checked."""
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    # No foreign key: the record must outlive the lead.
    lead_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    email: Mapped[str | None] = mapped_column(String(255), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))
