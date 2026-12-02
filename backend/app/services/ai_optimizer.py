from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.models.email_log import EmailLog
from app.models.lead import Lead

class AIOptimizer:
    @staticmethod
    async def get_best_send_time(lead: Lead, db: AsyncSession) -> int:
        result = await db.execute(select(func.extract("hour", EmailLog.sent_at).label("hour"), func.count(EmailLog.id).label("count")).where(EmailLog.workspace_id == lead.workspace_id, EmailLog.opened == True).group_by(func.extract("hour", EmailLog.sent_at)).order_by(func.count(EmailLog.id).desc()))
        best_hours = result.all()
        return int(best_hours[0][0]) if best_hours else 10

    @staticmethod
    async def should_pause_campaign(campaign_id: str, db: AsyncSession) -> dict:
        result = await db.execute(select(EmailLog).where(EmailLog.campaign_id == campaign_id).order_by(EmailLog.sent_at.desc()).limit(50))
        recent_logs = result.scalars().all()
        if not recent_logs: return {"pause":False,"reason":None}
        total = len(recent_logs); bounced = sum(1 for log in recent_logs if log.bounced)
        if bounced/total > 0.05: return {"pause":True,"reason":f"High bounce rate: {bounced/total:.1%}"}
        if total >= 100:
            replied = sum(1 for log in recent_logs if log.replied)
            if replied/total < 0.01: return {"pause":True,"reason":f"Low reply rate: {replied/total:.1%}"}
        return {"pause":False,"reason":None}

    @staticmethod
    async def score_subject_line(subject: str) -> dict:
        score = 50; word_count = len(subject.split())
        if 6 <= word_count <= 10: score += 15
        elif word_count < 3 or word_count > 15: score -= 15
        if "{{" in subject or "{" in subject: score += 10
        if "?" in subject: score += 5
        for word in ["free","guaranteed","act now","limited time","exclusive"]:
            if word in subject.lower(): score -= 10
        if any(w in subject.lower() for w in ["this","why","how","what","secret","mistake"]): score += 5
        return {"score":max(0,min(100,score))}
