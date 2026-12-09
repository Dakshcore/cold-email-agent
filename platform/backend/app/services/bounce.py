"""Decide whether a delivery failure means the address is dead (hard) or may work later (soft),
and what that does to the lead."""
import email, re
from app.models.lead import LeadStatus

HARD, SOFT = "hard", "soft"
# A lead is suppressed after this many temporary failures.
SOFT_BOUNCE_LIMIT = 3

# Status codes that start with 5 but say nothing about whether the address exists:
# mailbox full, message too large, a problem in the mail system, content refused, or a policy
# block (the receiver does not like the sender). Mailing the address again later can work.
_SOFT_5 = re.compile(r"^5\.(2\.[23]|3\.\d+|6\.\d+|7\.\d+)$")
_STATUS = re.compile(r"\b([245]\.\d{1,3}\.\d{1,3})\b")
_OURS = re.compile(r"<[^<>\s]+@coldemail\.local>")
_STILL_TRYING = re.compile(r"delay|will (be )?retr|still (being )?(trying|retried)|not yet (been )?delivered", re.I)

def classify_status(status: str) -> str | None:
    """Kind of bounce for an enhanced status code such as 5.1.1. None for a success code."""
    status = (status or "").strip()
    if status.startswith("4."): return SOFT
    if status.startswith("5."): return SOFT if _SOFT_5.match(status) else HARD
    return None

def classify_smtp(code: int, text) -> str:
    """Kind of bounce when the receiving server refuses the recipient while we are sending."""
    if isinstance(text, bytes): text = text.decode("utf-8", "replace")
    found = _STATUS.search(str(text or ""))
    if found and classify_status(found.group(1)): return classify_status(found.group(1))
    # 552 is "mailbox full" on most servers.
    return SOFT if int(code) < 500 or int(code) == 552 else HARD

def classify_report(msg) -> tuple[str | None, list[str]]:
    """Read a bounce message. Returns its kind and the Message-IDs of the email that failed.
    The kind is None for anything that is not a final failure: a delay notice (the server is
    still trying), a delivery receipt, or ordinary mail."""
    if msg.get_content_type() == "multipart/report" and str(msg.get_param("report-type", "")).lower() == "delivery-status":
        kind = None; ids = []
        for part in msg.walk():
            what = part.get_content_type()
            if what == "message/delivery-status":
                payload = part.get_payload()
                text = "\n".join(p.as_string() for p in payload) if isinstance(payload, list) else str(payload)
                status = re.search(r"^Status:\s*(\S+)", text, re.I | re.M)
                if re.search(r"^Action:\s*failed", text, re.I | re.M): kind = classify_status(status.group(1) if status else "") or HARD
            elif what == "message/rfc822":
                payload = part.get_payload()
                original = payload[0] if isinstance(payload, list) and payload else None
                if original is not None and original.get("Message-ID"): ids.append(original["Message-ID"].strip())
            elif what == "text/rfc822-headers":
                payload = part.get_payload(decode=True)
                text = payload.decode("utf-8", "replace") if payload else str(part.get_payload())
                found = email.message_from_string(text).get("Message-ID")
                if found: ids.append(found.strip())
        return (kind, ids) if kind else (None, [])
    # Some servers send a plain message instead of a standard report.
    sender = str(msg.get("From", "")).lower()
    if not re.search(r"mailer-daemon|postmaster|mail delivery (sub)?system", sender): return None, []
    body = msg.as_string(); ids = list(dict.fromkeys(_OURS.findall(body)))
    if not ids or _STILL_TRYING.search(str(msg.get("Subject", ""))): return None, []
    status = _STATUS.search(body); code = re.search(r"\b([45])\d\d\b", body)
    kind = classify_status(status.group(1)) if status else None
    if not kind and code: kind = SOFT if code.group(1) == "4" else HARD
    return (kind, ids) if kind else (None, [])

async def apply_bounce(lead, kind: str, db) -> bool:
    """Record a bounce against the lead. A hard bounce suppresses the address at once, a soft
    one only on the third. Returns True when the lead is now suppressed. The caller commits."""
    from app.services.compliance_service import ComplianceService
    from app.services.audit import AuditService
    from app.services.suppression import SuppressionService
    if kind == SOFT:
        lead.soft_bounces = (getattr(lead, "soft_bounces", 0) or 0) + 1
        await AuditService.record(db, lead.workspace_id, "bounced", lead=lead, bounce=kind, soft_bounces=lead.soft_bounces)
        if lead.soft_bounces < SOFT_BOUNCE_LIMIT: return False
    else:
        await AuditService.record(db, lead.workspace_id, "bounced", lead=lead, bounce=kind)
    await ComplianceService.stop_sequences(lead.id, db)
    if lead.status != LeadStatus.UNSUBSCRIBED: lead.status = LeadStatus.BOUNCED
    # The address is dead for every workspace, and stays suppressed even if the lead is deleted.
    await SuppressionService.add(db, lead.workspace_id, lead.email, "bounce", applies_to_all=True, lead=lead)
    return True
