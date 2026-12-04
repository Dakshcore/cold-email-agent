from pydantic import BaseModel, Field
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
    website: str | None = None; timezone: str | None = None
    class Config: from_attributes = True

class EvidenceCreate(BaseModel):
    text: str = Field(min_length=5, max_length=1000)
    source_url: str = Field(min_length=3, max_length=1000)

class EvidenceResponse(BaseModel):
    id: UUID; kind: str; text: str; source_url: str; published_at: datetime | None; found_at: datetime
    class Config: from_attributes = True
