from pydantic import BaseModel
from uuid import UUID
from datetime import datetime, timezone

class CampaignCreate(BaseModel):
    name: str; subject_template: str; body_template: str
    sender_name: str; sender_email: str; sequence_steps: list[dict] = []

class CampaignResponse(BaseModel):
    id: UUID; name: str; sender_name: str; sender_email: str; created_at: datetime
    class Config: from_attributes = True
