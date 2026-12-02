import uuid, hashlib
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.ab_test import ABTest, ABTestAssignment
from app.models.email_log import EmailLog
from app.models.lead import Lead

class ABTestingService:
    @staticmethod
    def assign_variant(test: ABTest, lead: Lead) -> str:
        hash_val = int(hashlib.md5(f"{test.id}{lead.id}".encode()).hexdigest(), 16) % 100
        cumulative = 0
        for variant, percentage in test.traffic_split.items():
            cumulative += percentage * 100
            if hash_val < cumulative: return variant
        return list(test.traffic_split.keys())[0]

    @staticmethod
    async def get_variant_content(test: ABTest, variant: str) -> dict:
        for v in test.variants:
            if v["variant"] == variant: return v
        return test.variants[0] if test.variants else {}

    @staticmethod
    async def check_winner(test_id: uuid.UUID, db: AsyncSession) -> dict | None:
        test = await db.get(ABTest, test_id)
        if not test or test.status != "running": return None
        result = await db.execute(select(ABTestAssignment).where(ABTestAssignment.test_id == test_id))
        assignments = result.scalars().all()
        variant_metrics = {}
        for a in assignments:
            if not a.email_log_id: continue
            log = await db.get(EmailLog, a.email_log_id)
            if not log: continue
            if a.variant not in variant_metrics: variant_metrics[a.variant] = {"opens":0,"clicks":0,"replies":0,"total":0}
            variant_metrics[a.variant]["total"] += 1
            if log.opened: variant_metrics[a.variant]["opens"] += 1
            if log.clicked: variant_metrics[a.variant]["clicks"] += 1
            if log.replied: variant_metrics[a.variant]["replies"] += 1
        variants = list(variant_metrics.keys())
        if len(variants) < 2: return None
        best_variant, best_rate = None, 0
        for variant, metrics in variant_metrics.items():
            if metrics["total"] < 50: return None
            reply_rate = metrics["replies"] / metrics["total"]
            if reply_rate > best_rate: best_rate = reply_rate; best_variant = variant
        if best_variant and best_rate > 0:
            test.winner_variant = best_variant; test.status = "completed"; test.completed_at = datetime.now(timezone.utc)
            await db.commit()
            return {"winner":best_variant,"metrics":variant_metrics}
        return {"metrics":variant_metrics}
