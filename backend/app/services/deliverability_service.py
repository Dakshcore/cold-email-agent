"""Mailbox health from real signals (bounces, opens, where warmup mail landed), the throttle
that follows from it, and DMARC aggregate reports."""
import gzip, io, logging, uuid, zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.models.email_log import EmailLog
from app.models.mailbox import Mailbox
from app.models.deliverability import SendingDomain, WarmupEmail, DmarcReport
from app.services.observability import MAILBOX_HEALTH

logger = logging.getLogger("cold_email_agent")

WINDOW_DAYS = 7
MIN_THROTTLE = 0.25
# Rates mean little on a handful of emails, so the open-rate and spam-folder rules wait for these.
MIN_DELIVERED = 20
MIN_PLACEMENTS = 5
MAX_SPAM_RATE = 20.0
MAX_REPORT_BYTES = 5 * 1024 * 1024

class DmarcError(ValueError):
    """The file is not a DMARC aggregate report."""

def _pct(part, whole): return round(100.0 * part / whole, 1) if whole else 0.0

class DeliverabilityService:
    # ------------------------------------------------------------------ mailbox health
    @staticmethod
    async def stats(address: str, db: AsyncSession, now: datetime | None = None) -> dict:
        """What happened to mail from this address over the last 7 days."""
        since = (now or datetime.now(timezone.utc)) - timedelta(days=WINDOW_DAYS)
        async def logs(*extra): return (await db.execute(select(func.count(EmailLog.id)).where(EmailLog.sent_from == address, EmailLog.sent_at >= since, *extra))).scalar() or 0
        async def warm(*extra): return (await db.execute(select(func.count(WarmupEmail.id)).where(WarmupEmail.sent_from == address, WarmupEmail.sent_at >= since, *extra))).scalar() or 0
        attempts = await logs(); hard = await logs(EmailLog.bounced == True, EmailLog.bounce_type == "hard")
        bounces = await logs(EmailLog.bounced == True); delivered = attempts - bounces
        opened = await logs(EmailLog.opened == True, EmailLog.bounced == False); replied = await logs(EmailLog.replied == True)
        inbox = await warm(WarmupEmail.placement == "inbox"); spam = await warm(WarmupEmail.placement == "spam")
        return {"window_days": WINDOW_DAYS, "attempts": attempts, "delivered": delivered, "bounces": bounces, "hard_bounces": hard, "soft_bounces": bounces - hard,
                "opened": opened, "replied": replied, "bounce_rate": _pct(bounces, attempts), "open_rate": _pct(opened, delivered), "reply_rate": _pct(replied, delivered),
                "warmup_sent": await warm(), "placements_checked": inbox + spam, "spam": spam, "missing": await warm(WarmupEmail.placement == "missing"),
                "spam_rate": _pct(spam, inbox + spam)}

    @staticmethod
    def score(s: dict) -> float:
        """Health from 0 to 100. Bounces cost up to 50 points (10 per percent), spam-folder
        placement up to 30 (0.6 per percent), a low open rate 20."""
        value = 100.0 - min(50.0, s["bounce_rate"] * 10) - min(30.0, s["spam_rate"] * 0.6 if s["placements_checked"] >= MIN_PLACEMENTS else 0.0)
        if s["delivered"] >= MIN_DELIVERED and s["open_rate"] < settings.min_open_rate: value -= 20.0
        return round(max(0.0, value), 1)

    @staticmethod
    def decide(throttle: float, s: dict) -> tuple[float, str | None, str]:
        """New throttle for a mailbox, a reason to pause its warmup (or None), and a word for the state.
        Called once a day, so a sick mailbox halves each day down to a quarter and a healthy one
        climbs back by a quarter each day."""
        throttle = throttle if throttle is not None else 1.0
        # One bounce on a small sample is noise, so the bounce rule needs at least two.
        if s["bounces"] >= 2 and s["bounce_rate"] > settings.max_bounce_rate:
            return MIN_THROTTLE, f"Bounce rate {s['bounce_rate']}% is over {settings.max_bounce_rate}%", "bouncing"
        if s["placements_checked"] >= MIN_PLACEMENTS and s["spam_rate"] > MAX_SPAM_RATE: return max(MIN_THROTTLE, round(throttle * 0.5, 2)), None, "landing in spam"
        if s["delivered"] >= MIN_DELIVERED and s["open_rate"] < settings.min_open_rate: return max(MIN_THROTTLE, round(throttle * 0.5, 2)), None, "low open rate"
        return min(1.0, round(throttle * 1.25, 2)), None, "healthy"

    @staticmethod
    async def refresh(db: AsyncSession, now: datetime | None = None) -> list[dict]:
        """Daily health check: recompute every mailbox's score and throttle from the last 7 days."""
        now = now or datetime.now(timezone.utc); out = []
        for m in (await db.execute(select(Mailbox))).scalars().all():
            s = await DeliverabilityService.stats(m.email, db, now)
            m.throttle, reason, state = DeliverabilityService.decide(m.throttle, s)
            m.reputation_score = DeliverabilityService.score(s); m.health_checked_at = now
            # A bounce problem stops the warmup until a person has looked at it.
            if reason and m.warmup_enabled and not m.warmup_paused_reason: m.warmup_paused_reason = reason
            out.append({"mailbox": m.email, "state": state, "throttle": m.throttle, "score": m.reputation_score, "warmup_paused": bool(m.warmup_paused_reason)})
        await db.commit(); return out

    @staticmethod
    async def export_gauges(db: AsyncSession):
        """Put each mailbox's stored score into the Prometheus gauge. Called when /metrics is read,
        because the score is worked out in the worker and this gauge lives in the API process."""
        for email, score in (await db.execute(select(Mailbox.email, Mailbox.reputation_score))).all(): MAILBOX_HEALTH.labels(mailbox=email).set(score)

    # ------------------------------------------------------------------ DMARC aggregate reports
    @staticmethod
    def unpack(data: bytes) -> bytes:
        """Reports arrive as plain XML, gzip or zip. Returns the XML."""
        if len(data) > MAX_REPORT_BYTES: raise DmarcError("Report is larger than 5 MB")
        try:
            if data[:2] == b"\x1f\x8b":
                with gzip.GzipFile(fileobj=io.BytesIO(data)) as f: data = f.read(MAX_REPORT_BYTES + 1)
            elif data[:2] == b"PK":
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    name = next((n for n in z.namelist() if n.lower().endswith(".xml")), None)
                    if not name or z.getinfo(name).file_size > MAX_REPORT_BYTES: raise DmarcError("No XML report inside the zip file")
                    data = z.read(name)
        except (OSError, EOFError, zipfile.BadZipFile) as e: raise DmarcError(f"Could not unpack the report: {e}")
        if len(data) > MAX_REPORT_BYTES: raise DmarcError("Report is larger than 5 MB")
        return data

    @staticmethod
    def parse_dmarc(data: bytes) -> dict:
        xml = DeliverabilityService.unpack(data)
        # A real report never declares its own entities. Refusing them keeps the parser safe.
        if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml: raise DmarcError("Report contains a document type declaration")
        try: root = ET.fromstring(xml)
        except ET.ParseError as e: raise DmarcError(f"Not valid XML: {e}")
        for el in root.iter(): el.tag = el.tag.rsplit("}", 1)[-1]
        def text(node, path): found = node.find(path) if node is not None else None; return (found.text or "").strip() if found is not None else ""
        def when(value):
            try: return datetime.fromtimestamp(int(value), timezone.utc)
            except (TypeError, ValueError, OverflowError, OSError): return None
        domain = text(root, "policy_published/domain").lower().rstrip("."); report_id = text(root, "report_metadata/report_id")
        if root.tag != "feedback" or not domain or not report_id: raise DmarcError("Not a DMARC aggregate report")
        rows = []; passed = failed = 0
        for record in root.findall("record"):
            try: count = max(0, int(text(record, "row/count") or 0))
            except ValueError: count = 0
            dkim = text(record, "row/policy_evaluated/dkim").lower(); spf = text(record, "row/policy_evaluated/spf").lower()
            # DMARC passes when either DKIM or SPF passes and lines up with the From domain.
            ok = "pass" in (dkim, spf); passed += count if ok else 0; failed += 0 if ok else count
            rows.append({"source_ip": text(record, "row/source_ip"), "count": count, "disposition": text(record, "row/policy_evaluated/disposition"),
                         "dkim": dkim, "spf": spf, "header_from": text(record, "identifiers/header_from")})
        return {"domain": domain, "org_name": text(root, "report_metadata/org_name") or "unknown", "report_id": report_id,
                "date_begin": when(text(root, "report_metadata/date_range/begin")), "date_end": when(text(root, "report_metadata/date_range/end")),
                "total": passed + failed, "passed": passed, "failed": failed, "rows": rows[:500]}

    @staticmethod
    async def store_dmarc(report: dict, workspace_id: uuid.UUID, db: AsyncSession) -> bool:
        """Save a parsed report. False when this workspace already has it."""
        new = (await db.execute(insert(DmarcReport).values(id=uuid.uuid4(), workspace_id=workspace_id, **report)
            .on_conflict_do_nothing(index_elements=["workspace_id", "org_name", "report_id"]).returning(DmarcReport.id))).scalar_one_or_none()
        await db.commit(); return new is not None

    @staticmethod
    async def ingest_dmarc_email(msg, db: AsyncSession) -> bool:
        """Store the DMARC reports attached to an email, for every workspace that set up the
        domain. True when the email was a report for one of our sending domains."""
        if not msg.is_multipart() and msg.get_content_type() not in ("application/zip", "application/gzip", "application/x-gzip", "text/xml", "application/xml"): return False
        handled = False
        for part in msg.walk():
            name = (part.get_filename() or "").lower()
            if part.is_multipart() or not (name.endswith((".xml", ".gz", ".zip")) or part.get_content_type() in ("application/zip", "application/gzip", "application/x-gzip")): continue
            try: report = DeliverabilityService.parse_dmarc(part.get_payload(decode=True) or b"")
            except DmarcError: continue
            owners = (await db.execute(select(SendingDomain.workspace_id).where(SendingDomain.domain == report["domain"]))).scalars().all()
            for ws in owners: await DeliverabilityService.store_dmarc(report, ws, db); handled = True
        return handled

    @staticmethod
    async def dmarc_summary(workspace_id: uuid.UUID, db: AsyncSession, days: int = 30) -> list[dict]:
        """Per domain: how much mail receivers saw and how much of it passed DMARC."""
        since = datetime.now(timezone.utc) - timedelta(days=days)
        result = await db.execute(select(DmarcReport.domain, func.count(DmarcReport.id), func.sum(DmarcReport.total), func.sum(DmarcReport.passed), func.sum(DmarcReport.failed), func.max(DmarcReport.date_end))
            .where(DmarcReport.workspace_id == workspace_id, DmarcReport.created_at >= since).group_by(DmarcReport.domain).order_by(DmarcReport.domain))
        return [{"domain": d, "reports": n, "messages": int(t or 0), "passed": int(p or 0), "failed": int(f or 0), "pass_rate": _pct(int(p or 0), int(t or 0)),
                 "latest": latest.isoformat() if latest else None, "window_days": days} for d, n, t, p, f, latest in result.all()]
