"""The consent and contact record: where each lead came from, why they could be emailed, every email,
every refusal, every opt-out and bounce, with times.

Rows are only ever added. The database refuses UPDATE, DELETE and TRUNCATE on the table (migration 0004).
Each row's hash covers its own fields and the hash of the row before it in the same workspace, so a row
changed or removed by someone with direct database access breaks the chain, and `verify` finds where."""
import csv, hashlib, io, json, uuid
from datetime import datetime, timezone
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.compliance import AuditEvent

GENESIS = "0" * 64
# Columns of the CSV export, in order.
COLUMNS = ("id", "created_at", "kind", "email", "lead_id", "detail", "prev_hash", "hash")

def _canonical(workspace_id, lead_id, email, kind, detail, created_at, prev_hash) -> bytes:
    return json.dumps({"workspace_id": str(workspace_id), "lead_id": str(lead_id) if lead_id else None, "email": email, "kind": kind,
                       "detail": detail, "created_at": created_at.astimezone(timezone.utc).isoformat(timespec="microseconds"), "prev_hash": prev_hash},
                      sort_keys=True, separators=(",", ":"), default=str).encode()

def event_hash(workspace_id, lead_id, email, kind, detail, created_at, prev_hash) -> str:
    return hashlib.sha256(_canonical(workspace_id, lead_id, email, kind, detail, created_at, prev_hash)).hexdigest()

def _clean(detail: dict) -> dict:
    # Stored as JSONB and read back the same way, so the hash computed now matches the one computed on verify.
    return json.loads(json.dumps(detail or {}, default=str))

def sends_after_opt_out(events: list) -> list[dict]:
    """Emails recorded as sent to an address after that address opted out, in event order. Should always be empty."""
    out_at = {}; found = []
    for e in events:
        if e.kind == "opted_out" and e.email: out_at.setdefault(e.email, e.id)
        elif e.kind == "email_sent" and e.email in out_at:
            found.append({"event_id": e.id, "email": e.email, "opted_out_event_id": out_at[e.email]})
    return found

class AuditService:
    @staticmethod
    async def record(db: AsyncSession, workspace_id, kind: str, /, lead=None, email: str | None = None, **detail) -> AuditEvent:
        """Add one event. It is saved with the caller's commit, so it exists exactly when the thing it records does.
        The first three are positional-only, so a detail field may itself be called `kind`."""
        # One writer per workspace at a time, until the commit, so two events cannot both follow the same row.
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"audit:{workspace_id}"})
        prev = (await db.execute(select(AuditEvent.hash).where(AuditEvent.workspace_id == workspace_id).order_by(AuditEvent.id.desc()).limit(1))).scalar_one_or_none() or GENESIS
        lead_id = getattr(lead, "id", None) if lead is not None else None
        address = (email or getattr(lead, "email", None) or "").strip().lower() or None
        detail = _clean(detail); now = datetime.now(timezone.utc)
        event = AuditEvent(workspace_id=workspace_id, lead_id=lead_id, email=address, kind=kind, detail=detail, created_at=now, prev_hash=prev,
                           hash=event_hash(workspace_id, lead_id, address, kind, detail, now, prev))
        db.add(event); await db.flush(); return event

    @staticmethod
    async def events(db: AsyncSession, workspace_id, email: str | None = None) -> list[AuditEvent]:
        query = select(AuditEvent).where(AuditEvent.workspace_id == workspace_id)
        if email: query = query.where(AuditEvent.email == email.strip().lower())
        return list((await db.execute(query.order_by(AuditEvent.id))).scalars().all())

    @staticmethod
    def verify_chain(events: list) -> dict:
        """Recompute every hash in order. Returns ok, the number of rows, and the first row that does not match."""
        prev = GENESIS
        for e in events:
            expected = event_hash(e.workspace_id, e.lead_id, e.email, e.kind, e.detail, e.created_at, prev)
            if e.prev_hash != prev or e.hash != expected:
                return {"ok": False, "events": len(events), "first_bad_id": e.id,
                        "problem": "the row before it was changed or removed" if e.prev_hash != prev else "this row was changed"}
            prev = e.hash
        return {"ok": True, "events": len(events), "first_bad_id": None, "problem": None}

    @staticmethod
    def to_csv(events: list) -> str:
        out = io.StringIO(); writer = csv.writer(out)
        writer.writerow(COLUMNS)
        for e in events:
            writer.writerow([e.id, e.created_at.astimezone(timezone.utc).isoformat(), e.kind, e.email or "", e.lead_id or "",
                             json.dumps(e.detail, sort_keys=True, ensure_ascii=False), e.prev_hash, e.hash])
        return out.getvalue()

    @staticmethod
    def to_pdf(events: list, title: str, check: dict) -> bytes:
        from fpdf import FPDF
        # The built-in PDF fonts cover Latin-1 only. Other characters print as "?"; the CSV keeps them exactly.
        def latin(s) -> str: return str(s).encode("latin-1", "replace").decode("latin-1")
        pdf = FPDF(orientation="L", format="A4"); pdf.set_auto_page_break(True, margin=12); pdf.add_page()
        pdf.set_font("Helvetica", "B", 13); pdf.cell(0, 8, latin(title), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", size=9)
        made = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        state = f"Hash chain intact over {check['events']} events." if check["ok"] else f"Hash chain BROKEN at event {check['first_bad_id']}: {check['problem']}."
        pdf.multi_cell(0, 5, latin(f"Generated {made}. {state} Each row's SHA-256 hash covers the row and the hash before it."), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
        widths = (14, 38, 34, 58, 133); heads = ("#", "Time (UTC)", "Event", "Email", "Detail")
        pdf.set_font("Helvetica", "B", 8)
        for w, h in zip(widths, heads): pdf.cell(w, 6, h, border=1)
        pdf.ln(); pdf.set_font("Helvetica", size=7)
        for e in events:
            detail = "; ".join(f"{k}: {v}" for k, v in sorted(e.detail.items()) if v not in (None, "", [], {}))
            cells = (str(e.id), e.created_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), e.kind, e.email or "", detail[:400])
            pdf.multi_cell(sum(widths), 4.5, latin("   |   ".join(cells)), border="B", new_x="LMARGIN", new_y="NEXT")
        return bytes(pdf.output())
