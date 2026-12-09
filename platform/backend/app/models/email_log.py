import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Boolean, DateTime, ForeignKey, Text, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class EmailLog(Base):
    __tablename__ = "email_logs"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id"))
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campaigns.id"), nullable=True)
    subject: Mapped[str] = mapped_column(String(500))
    body_html: Mapped[str] = mapped_column(Text)
    body_text: Mapped[str] = mapped_column(Text)
    # The From address. The daily cap of the default SMTP account is counted from this.
    sent_from: Mapped[str | None] = mapped_column(String(255), index=True)
    message_id: Mapped[str | None] = mapped_column(String(500))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    opened: Mapped[bool] = mapped_column(Boolean, default=False)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    clicked: Mapped[bool] = mapped_column(Boolean, default=False)
    clicked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The same, counting only opens and clicks that look like a person (see app/services/tracking_service.py).
    # Apple Mail Privacy Protection fetches the pixel for the reader, and mail scanners follow links on delivery.
    human_opened: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    human_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    human_clicked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    human_clicked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replied: Mapped[bool] = mapped_column(Boolean, default=False)
    bounced: Mapped[bool] = mapped_column(Boolean, default=False)
    # "hard" (the address is dead) or "soft" (a temporary failure). Empty when not bounced.
    bounce_type: Mapped[str | None] = mapped_column(String(10))
    # The researched fact this email opens with, and where it came from. The URL is copied so it survives the evidence row.
    evidence_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("evidence.id", ondelete="SET NULL"), nullable=True)
    evidence_url: Mapped[str | None] = mapped_column(String(1000))
    # What the claim check did: who checked, and any sentences it removed because no source backed them.
    claim_check: Mapped[dict | None] = mapped_column(JSON)
    # The job of this email in the sequence: first, value, proof, question, breakup, or reply.
    step_type: Mapped[str | None] = mapped_column(String(20))
    # How the lead's answer was read: positive, negative, out_of_office, wrong_person or neutral.
    reply_class: Mapped[str | None] = mapped_column(String(20))
    # The country whose rules applied and the basis the email was sent on (see app/services/jurisdiction.py).
    jurisdiction: Mapped[str | None] = mapped_column(String(2))
    legal_basis: Mapped[str | None] = mapped_column(String(40))
