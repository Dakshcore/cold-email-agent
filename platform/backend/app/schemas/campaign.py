import re
from pydantic import BaseModel, Field, field_validator, model_validator
from uuid import UUID
from datetime import datetime
from app.services.email_generator import STEP_TYPES
from app.services.pacing import zone_or_none

class SequenceStep(BaseModel):
    """One follow-up. `type` is its job: value (something useful), proof, question, or breakup (the last one)."""
    type: str = "value"
    delay_days: int = Field(3, ge=1, le=60)
    subject_template: str = ""
    body_template: str = ""

    @field_validator("type")
    @classmethod
    def known_type(cls, v):
        v = (v or "").strip().lower()
        if v not in STEP_TYPES: raise ValueError(f"type must be one of {', '.join(STEP_TYPES)}")
        return v

class CampaignCreate(BaseModel):
    name: str; subject_template: str; body_template: str
    sender_name: str; sender_email: str
    sequence_steps: list[SequenceStep] = Field(default_factory=list, max_length=10)
    send_window: str = "9-17"
    timezone: str = "UTC"
    # False (default): every email waits in the review queue. True: emails from a mailbox that has proven
    # itself go out without review (see AUTO_SEND_MIN_SENDS and AUTO_SEND_MAX_BOUNCE_RATE).
    auto_send: bool = False

    @field_validator("send_window")
    @classmethod
    def hours(cls, v):
        m = re.fullmatch(r"\s*(\d{1,2})\s*-\s*(\d{1,2})\s*", v or "")
        if not m or not 0 <= int(m[1]) < int(m[2]) <= 24: raise ValueError("send_window must be hours like 9-17 (start before end, 0 to 24)")
        return f"{int(m[1])}-{int(m[2])}"

    @field_validator("timezone")
    @classmethod
    def zone(cls, v):
        if zone_or_none(v) is None: raise ValueError("timezone must be an IANA name such as Europe/London or America/New_York")
        return v.strip()

    @model_validator(mode="after")
    def breakup_last(self):
        if any(s.type == "breakup" for s in self.sequence_steps[:-1]): raise ValueError("A breakup email can only be the last step")
        return self

class CampaignResponse(BaseModel):
    id: UUID; name: str; sender_name: str; sender_email: str; created_at: datetime
    sequence_steps: list[dict] = []; send_window: str = "9-17"; timezone: str = "UTC"; auto_send: bool = False
    class Config: from_attributes = True

class CampaignUpdate(BaseModel):
    auto_send: bool | None = None

class ABVariant(BaseModel):
    subject: str = ""
    body_template: str = ""

class ABTestCreate(BaseModel):
    """Variant A is the campaign's own text unless given. Variant B must change the subject or the body."""
    name: str = "Subject test"
    a: ABVariant = Field(default_factory=ABVariant)
    b: ABVariant

    @model_validator(mode="after")
    def b_differs(self):
        if not (self.b.subject.strip() or self.b.body_template.strip()): raise ValueError("Variant B needs a subject or a body")
        if self.a.subject.strip() == self.b.subject.strip() and self.a.body_template.strip() == self.b.body_template.strip(): raise ValueError("The two variants are the same")
        return self
