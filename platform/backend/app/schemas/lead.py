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
    source: str | None = None; country: str | None = None; country_from: str | None = None; subscriber_type: str | None = None
    address_source: str | None = None; consent_at: datetime | None = None; consent_source: str | None = None
    # How this lead may be emailed under their country's rules, or why not.
    legal_basis: str | None = None; send_block: str | None = None
    class Config: from_attributes = True

class LeadComplianceUpdate(BaseModel):
    """What the rules of the lead's country turn on. Fields left out are not changed; an empty string clears one."""
    country: str | None = Field(default=None, max_length=2)
    subscriber_type: str | None = Field(default=None, pattern="^(corporate|individual|)$")
    address_source: str | None = Field(default=None, max_length=1000)
    consent_at: datetime | None = None
    consent_source: str | None = Field(default=None, max_length=1000)

class EvidenceCreate(BaseModel):
    text: str = Field(min_length=5, max_length=1000)
    source_url: str = Field(min_length=3, max_length=1000)

class EvidenceResponse(BaseModel):
    id: UUID; kind: str; text: str; source_url: str; published_at: datetime | None; found_at: datetime
    class Config: from_attributes = True

class SuppressionCreate(BaseModel):
    # An address (someone@acme.io) or a domain (acme.io, which also covers its subdomains).
    value: str = Field(min_length=3, max_length=255)
    note: str | None = Field(default=None, max_length=500)

class SuppressionResponse(BaseModel):
    id: UUID; value: str; kind: str; reason: str; applies_to_all: bool; note: str | None; created_at: datetime
    class Config: from_attributes = True

class AuditEventResponse(BaseModel):
    id: int; created_at: datetime; kind: str; email: str | None; lead_id: UUID | None; detail: dict; prev_hash: str; hash: str
    class Config: from_attributes = True
