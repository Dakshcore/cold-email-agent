from pydantic import BaseModel
from uuid import UUID
from datetime import datetime, timezone

class LeadCreate(BaseModel):
    email: str
    first_name: str | None = None
    last_name: str | None = None
    company: str | None = None
    title: str | None = None
    linkedin_url: str | None = None

class LeadResponse(BaseModel):
    id: UUID; email: str; first_name: str | None; last_name: str | None
    company: str | None; title: str | None; status: str; email_verified: bool; created_at: datetime
    class Config: from_attributes = True
