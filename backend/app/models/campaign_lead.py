import uuid
from datetime import datetime, timezone
from sqlalchemy import String, DateTime, ForeignKey, Integer, Boolean, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class CampaignLead(Base):
    __tablename__ = "campaign_leads"
    # One row per lead per campaign. The row is written before the first email goes out,
    # so two runs of the same campaign cannot both email the same person.
    __table_args__ = (UniqueConstraint("campaign_id", "lead_id", name="uq_campaign_leads_campaign_lead"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    campaign_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campaigns.id"))
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id"))
    # 0: the first email is waiting for the lead's send window or the company limit. 1 and up: the next follow-up.
    current_step: Mapped[int] = mapped_column(Integer, default=1)
    last_contacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_contact_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
