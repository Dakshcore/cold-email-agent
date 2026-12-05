import uuid
from datetime import datetime, timezone
from sqlalchemy import String, DateTime, ForeignKey, Text, Integer, JSON, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class ReviewQueue(Base):
    __tablename__ = "review_queue"
    # The sequence run looks up the approved email for a lead, campaign and step.
    __table_args__ = (Index("ix_review_queue_lead_campaign_step", "lead_id", "campaign_id", "step"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id"))
    campaign_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campaigns.id"))
    subject: Mapped[str] = mapped_column(String(500))
    body_html: Mapped[str] = mapped_column(Text)
    body_text: Mapped[str] = mapped_column(Text)
    # pending or edited: waiting for a person. approved: a campaign email that will go out at the next
    # sequence run inside the lead's hours (an approved answer to a reply is sent at once). sent, rejected.
    status: Mapped[str] = mapped_column(String(50), default="pending")
    # email: a campaign email. booking: an answer to a positive reply with the calendar link.
    # referral: an answer to "wrong person" asking who to talk to.
    kind: Mapped[str] = mapped_column(String(20), default="email", server_default="email")
    # Message-ID of the lead's reply. The answer is sent in the same thread.
    in_reply_to: Mapped[str | None] = mapped_column(String(500))
    # Campaign emails: 0 is the first email, n is follow-up n. Empty for answers to replies.
    step: Mapped[int | None] = mapped_column(Integer)
    # The mailbox it would have gone out from when it was held, and why it was held.
    sender: Mapped[str | None] = mapped_column(String(255))
    held_because: Mapped[str | None] = mapped_column(String(255))
    # What the send log needs once it goes out: the cited fact, the claim check, the step type, the A/B variant.
    meta: Mapped[dict | None] = mapped_column(JSON)
    # Set when an approved campaign email has gone out.
    email_log_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("email_logs.id", ondelete="SET NULL"))
    reviewer_notes: Mapped[str | None] = mapped_column(Text)
    edited_subject: Mapped[str | None] = mapped_column(String(500))
    edited_body: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[str | None] = mapped_column(String(255))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
