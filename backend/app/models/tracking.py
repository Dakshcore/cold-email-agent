from datetime import datetime, timezone
from sqlalchemy import String, DateTime, Boolean, BigInteger, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class TrackingEvent(Base):
    """One request for an email's open pixel or one of its tracked links, and whether it looks like a person.
    The IP address is not stored: nothing here needs it."""
    __tablename__ = "tracking_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    email_log_id = mapped_column(UUID(as_uuid=True), ForeignKey("email_logs.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # open or click
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    url: Mapped[str | None] = mapped_column(Text)
    machine: Mapped[bool] = mapped_column(Boolean, default=False)
    # Why it was counted as a machine: apple_mpp, script, too_soon, burst. Empty for a person.
    reason: Mapped[str | None] = mapped_column(String(40))
