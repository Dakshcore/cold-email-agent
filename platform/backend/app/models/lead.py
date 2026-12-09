import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Boolean, Integer, DateTime, Float, ForeignKey, UniqueConstraint, Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base
import enum

class LeadStatus(str, enum.Enum):
    NEW = "new"; VERIFIED = "verified"; INVALID = "invalid"; ENRICHED = "enriched"
    IN_CAMPAIGN = "in_campaign"; CONTACTED = "contacted"; REPLIED = "replied"
    UNSUBSCRIBED = "unsubscribed"; BOUNCED = "bounced"

class Lead(Base):
    __tablename__ = "leads"
    # The same address may be a lead in two workspaces, but only once in each.
    __table_args__ = (UniqueConstraint("workspace_id", "email", name="uq_leads_workspace_email"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    first_name: Mapped[str | None] = mapped_column(String(100))
    last_name: Mapped[str | None] = mapped_column(String(100))
    company: Mapped[str | None] = mapped_column(String(255))
    title: Mapped[str | None] = mapped_column(String(255))
    linkedin_url: Mapped[str | None] = mapped_column(String(500))
    # The company website, when the import gave one. Research reads it; without it, the email domain is used.
    website: Mapped[str | None] = mapped_column(String(500))
    # IANA name such as Europe/London. Emails reach the lead inside the campaign's hours in this zone.
    timezone: Mapped[str | None] = mapped_column(String(64))
    # Where this lead came from: the import file and row, or "api".
    source: Mapped[str | None] = mapped_column(String(500))
    # ISO 3166 country whose rules apply to emailing this person, e.g. GB. Given at import or worked out from the
    # address and timezone. country_from says how: import, email domain, timezone or default.
    country: Mapped[str | None] = mapped_column(String(2))
    country_from: Mapped[str | None] = mapped_column(String(20))
    # corporate (a company, LLP or public body) or individual (sole trader, partnership, a person). UK rules differ.
    subscriber_type: Mapped[str | None] = mapped_column(String(20))
    # Where this address is published (a team page, a directory), which some countries require for emailing without consent.
    address_source: Mapped[str | None] = mapped_column(String(1000))
    # Recorded consent to be emailed: when, and where it was given.
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consent_source: Mapped[str | None] = mapped_column(String(1000))
    # The rule set's verdict, saved so campaigns can skip refused leads. Checked again at every send.
    legal_basis: Mapped[str | None] = mapped_column(String(40))
    send_block: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[LeadStatus] = mapped_column(SAEnum(LeadStatus), default=LeadStatus.NEW)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    verification_score: Mapped[float | None] = mapped_column(Float)
    enrichment_data: Mapped[dict | None] = mapped_column(JSONB, default=dict)
    do_not_contact: Mapped[bool] = mapped_column(Boolean, default=False)
    # Temporary delivery failures so far. At three the address is treated as dead.
    soft_bounces: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
