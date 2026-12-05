import uuid
from datetime import datetime, timezone
from sqlalchemy import String, DateTime, Text, JSON, ForeignKey, Boolean
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class Campaign(Base):
    __tablename__ = "campaigns"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    subject_template: Mapped[str] = mapped_column(Text)
    body_template: Mapped[str] = mapped_column(Text)
    sender_name: Mapped[str] = mapped_column(String(100))
    sender_email: Mapped[str] = mapped_column(String(255))
    # Follow-ups after the first email: [{"type": "proof", "delay_days": 3, "subject_template": "", "body_template": ""}].
    sequence_steps: Mapped[list] = mapped_column(JSON, default=list)
    # Emails reach each lead between these hours, Monday to Friday, in the lead's timezone or this one.
    send_window: Mapped[str] = mapped_column(String(20), default="9-17", server_default="9-17")
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", server_default="UTC")
    # False: every email of this campaign waits for a person to approve it in the review queue.
    # True: an email goes out without review when its mailbox has proven itself (see AUTO_SEND_MIN_SENDS).
    auto_send: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
