"""The suppression list: addresses and domains that must not be emailed.

It is checked twice, as the draft agent's ledger does: when a campaign picks its leads (so a suppressed
lead never takes a slot) and again inside every send (so nothing that slipped past the first check goes out).
Opt-outs and bounces are added here automatically and apply to every workspace."""
import re, uuid
from sqlalchemy import select, delete, exists, and_, or_, func, literal
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.compliance import Suppression
from app.services.audit import AuditService

# Reasons that come from the recipient or their mail server. These cannot be removed through the app.
AUTOMATIC = ("unsubscribe", "reply", "bounce")
REASONS = AUTOMATIC + ("manual", "import")
_DOMAIN = re.compile(r"^(?=.{3,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_EMAIL = re.compile(r"^[^@\s]{1,64}@([^@\s]+)$")

def normalise(entry: str) -> tuple[str, str]:
    """An address or a domain, lower-cased. Accepts 'someone@acme.io', 'acme.io', '@acme.io' and '*.acme.io'.
    Raises ValueError for anything else."""
    value = (entry or "").strip().lower().rstrip(".")
    m = _EMAIL.match(value)
    if m:
        if not _DOMAIN.match(m.group(1)): raise ValueError(f"Not a valid address: {entry!r}")
        return value, "email"
    value = value.removeprefix("*.").removeprefix("@")
    if not _DOMAIN.match(value): raise ValueError(f"Not an address or a domain: {entry!r}")
    return value, "domain"

def candidates(address: str) -> list[str]:
    """The values that would block this address: itself, its domain and each parent domain (mail.acme.io, acme.io)."""
    address = (address or "").strip().lower()
    domain = address.rsplit("@", 1)[-1]; labels = domain.split(".")
    return [address] + [".".join(labels[i:]) for i in range(len(labels) - 1)]

def _visible(workspace_id):
    return or_(Suppression.applies_to_all == True, Suppression.workspace_id == workspace_id)

class SuppressionService:
    @staticmethod
    async def blocked(address: str, workspace_id, db: AsyncSession) -> Suppression | None:
        """The entry that stops mail to this address for this workspace, or None."""
        return (await db.execute(select(Suppression).where(Suppression.value.in_(candidates(address)), _visible(workspace_id))
                                 .order_by(Suppression.created_at).limit(1))).scalars().first()

    @staticmethod
    def not_suppressed(lead_table):
        """SQL condition for a lead query: no suppression entry blocks the lead's address."""
        address = func.lower(lead_table.email)
        return ~exists().where(or_(Suppression.applies_to_all == True, Suppression.workspace_id == lead_table.workspace_id),
            or_(Suppression.value == address,
                and_(Suppression.kind == "domain", or_(address.like(literal("%@") + Suppression.value), address.like(literal("%.") + Suppression.value)))))

    @staticmethod
    async def add(db: AsyncSession, workspace_id, entry: str, reason: str, applies_to_all: bool = False, note: str | None = None, lead=None) -> Suppression:
        """Add an entry (the caller commits). Adding one that exists keeps it, and widens it to every workspace if asked."""
        if reason not in REASONS: raise ValueError(f"reason must be one of {', '.join(REASONS)}")
        value, kind = normalise(entry)
        stmt = insert(Suppression).values(id=uuid.uuid4(), workspace_id=workspace_id, value=value, kind=kind, reason=reason,
                                          applies_to_all=applies_to_all, note=(note or None) and note[:500])
        stmt = stmt.on_conflict_do_update(constraint="uq_suppressions_workspace_value",
                                          set_={"applies_to_all": Suppression.applies_to_all | stmt.excluded.applies_to_all})
        await db.execute(stmt)
        await AuditService.record(db, workspace_id, "suppressed", lead=lead, email=value if kind == "email" else None,
                                  value=value, scope=kind, reason=reason, all_workspaces=applies_to_all, note=note)
        return (await db.execute(select(Suppression).where(Suppression.workspace_id == workspace_id, Suppression.value == value))).scalar_one()

    @staticmethod
    async def list(db: AsyncSession, workspace_id) -> list[Suppression]:
        """This workspace's own entries. Opt-outs recorded by other workspaces apply here too but are not listed."""
        return list((await db.execute(select(Suppression).where(Suppression.workspace_id == workspace_id).order_by(Suppression.created_at.desc()))).scalars().all())

    @staticmethod
    async def remove(db: AsyncSession, workspace_id, suppression_id) -> bool:
        """Remove an entry the user added. Opt-outs and bounces stay: an opt-out cannot be undone by the sender."""
        row = await db.get(Suppression, suppression_id)
        if not row or row.workspace_id != workspace_id: raise LookupError("Suppression not found")
        if row.reason in AUTOMATIC: raise PermissionError(f"An entry from a {row.reason} cannot be removed")
        await db.execute(delete(Suppression).where(Suppression.id == row.id))
        await AuditService.record(db, workspace_id, "unsuppressed", email=row.value if row.kind == "email" else None, value=row.value, scope=row.kind, reason=row.reason)
        await db.commit(); return True
