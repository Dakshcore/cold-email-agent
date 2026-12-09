import uuid
from datetime import datetime, timezone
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
    # Smallest always-valid p-value seen so far. It only goes down, so checking every hour does not inflate false winners.
    p_value: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

class ABTestAssignment(Base):
    __tablename__ = "ab_test_assignments"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    test_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ab_tests.id"))
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id"))
    variant: Mapped[str] = mapped_column(String(10))
    email_log_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("email_logs.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
