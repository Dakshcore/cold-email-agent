"""A/B tests of a campaign's first email: two variants, A (the control) and B.

Each lead gets a variant from a hash of the test and lead ids, so the same lead always gets the same one.
The metric is the share of leads who replied to the campaign, not counting out-of-office replies.

Checking a plain p-value every hour and stopping at the first p < 0.05 finds a false winner far more
often than 5% of the time. This uses a mixture sequential probability ratio test (mSPRT, Johari et al.)
instead: its p-value stays valid however often it is looked at. A winner needs that p-value at or below
AB_ALPHA and at least AB_MIN_SAMPLE sends in each variant."""
import hashlib, math, uuid
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.config import settings
from app.models.ab_test import ABTest, ABTestAssignment
from app.models.email_log import EmailLog
from app.models.lead import Lead

VARIANTS = ("A", "B")

def msprt_p_value(replies_a: int, n_a: int, replies_b: int, n_b: int, effect: float, previous: float | None = None) -> float:
    """Always-valid p-value for "the two reply rates are equal", from a normal mixture with spread `effect`.
    It is the running minimum of 1/likelihood ratio, so it only goes down."""
    previous = 1.0 if previous is None else previous
    if n_a <= 0 or n_b <= 0 or effect <= 0: return previous
    p_a, p_b = replies_a / n_a, replies_b / n_b
    v = p_a * (1 - p_a) / n_a + p_b * (1 - p_b) / n_b
    if v <= 0: return previous
    tau2 = effect ** 2; diff = p_b - p_a
    log_lr = 0.5 * math.log(v / (v + tau2)) + tau2 * diff ** 2 / (2 * v * (v + tau2))
    return min(previous, 1.0, math.exp(-log_lr) if log_lr < 700 else 0.0)

class ABTestingService:
    @staticmethod
    def assign_variant(test: ABTest, lead: Lead) -> str:
        hash_val = int(hashlib.md5(f"{test.id}{lead.id}".encode()).hexdigest(), 16) % 10_000 / 10_000
        cumulative = 0.0; split = test.traffic_split or {v: 1 / len(VARIANTS) for v in VARIANTS}
        for variant, share in split.items():
            cumulative += float(share)
            if hash_val < cumulative: return variant
        return list(split.keys())[-1]

    @staticmethod
    def content(test: ABTest, variant: str) -> dict:
        return next((v for v in test.variants if v.get("variant") == variant), test.variants[0] if test.variants else {"variant": variant})

    @staticmethod
    async def current_test(campaign_id: uuid.UUID, db: AsyncSession) -> ABTest | None:
        return (await db.execute(select(ABTest).where(ABTest.campaign_id == campaign_id, ABTest.status.in_(["running", "completed"]))
            .order_by(ABTest.created_at.desc()).limit(1))).scalars().first()

    @staticmethod
    async def variant_for(campaign_id: uuid.UUID, lead: Lead, db: AsyncSession) -> tuple[ABTest | None, dict | None]:
        """(running test, variant) for a first email. Once a test has a winner every lead gets the winner,
        and no test is returned because nothing more is being measured."""
        test = await ABTestingService.current_test(campaign_id, db)
        if test is None: return None, None
        if test.status == "completed": return None, ABTestingService.content(test, test.winner_variant) if test.winner_variant else None
        return test, ABTestingService.content(test, ABTestingService.assign_variant(test, lead))

    @staticmethod
    async def metrics(test: ABTest, db: AsyncSession) -> dict:
        """Per variant: leads emailed and leads who replied to the campaign (out-of-office replies do not count)."""
        rows = (await db.execute(select(ABTestAssignment.variant, ABTestAssignment.lead_id).join(EmailLog, EmailLog.id == ABTestAssignment.email_log_id)
            .where(ABTestAssignment.test_id == test.id, EmailLog.message_id.isnot(None)))).all()
        replied = set((await db.execute(select(EmailLog.lead_id).where(EmailLog.campaign_id == test.campaign_id, EmailLog.replied == True,
            func.coalesce(EmailLog.reply_class, "") != "out_of_office"))).scalars().all())
        out = {v: {"sent": 0, "replies": 0} for v in VARIANTS}
        for variant, lead_id in rows:
            m = out.setdefault(variant, {"sent": 0, "replies": 0}); m["sent"] += 1; m["replies"] += lead_id in replied
        for m in out.values(): m["reply_rate"] = round(m["replies"] / m["sent"], 4) if m["sent"] else 0.0
        return out

    @staticmethod
    def decide(metrics: dict, previous_p: float | None) -> tuple[float, str | None]:
        """(new always-valid p-value, winner or None)."""
        a, b = metrics.get("A", {"sent": 0, "replies": 0}), metrics.get("B", {"sent": 0, "replies": 0})
        p = msprt_p_value(a["replies"], a["sent"], b["replies"], b["sent"], settings.ab_effect_size, previous_p)
        if p > settings.ab_alpha or min(a["sent"], b["sent"]) < settings.ab_min_sample: return p, None
        rate_a, rate_b = a["replies"] / a["sent"], b["replies"] / b["sent"]
        return p, (None if rate_a == rate_b else "A" if rate_a > rate_b else "B")

    @staticmethod
    async def check_winner(test_id: uuid.UUID, db: AsyncSession) -> dict | None:
        test = await db.get(ABTest, test_id)
        if not test or test.status != "running": return None
        metrics = await ABTestingService.metrics(test, db)
        p, winner = ABTestingService.decide(metrics, test.p_value)
        test.p_value = p
        if winner:
            test.winner_variant = winner; test.status = "completed"; test.confidence_level = round(1 - p, 4); test.completed_at = datetime.now(timezone.utc)
        await db.commit()
        return {"winner": winner, "p_value": p, "metrics": metrics}
