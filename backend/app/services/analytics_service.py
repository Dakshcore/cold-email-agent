from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_
from app.models.lead import Lead
from app.models.email_log import EmailLog
from app.models.meeting import Meeting

class AnalyticsService:
    @staticmethod
    async def get_dashboard_stats(workspace_id, db: AsyncSession) -> dict:
        mine = EmailLog.workspace_id == workspace_id
        total_leads = (await db.execute(select(func.count(Lead.id)).where(Lead.workspace_id == workspace_id))).scalar()
        total_sent = (await db.execute(select(func.count(EmailLog.id)).where(mine))).scalar()
        total_opened = (await db.execute(select(func.count(EmailLog.id)).where(mine, EmailLog.opened == True))).scalar()
        total_clicked = (await db.execute(select(func.count(EmailLog.id)).where(mine, EmailLog.clicked == True))).scalar()
        total_replied = (await db.execute(select(func.count(EmailLog.id)).where(mine, EmailLog.replied == True))).scalar()
        total_bounced = (await db.execute(select(func.count(EmailLog.id)).where(mine, EmailLog.bounced == True))).scalar()
        total_meetings = (await db.execute(select(func.count(Meeting.id)).join(Lead, Lead.id == Meeting.lead_id).where(Lead.workspace_id == workspace_id))).scalar()
        return {"total_leads":total_leads,"total_sent":total_sent,"total_opened":total_opened,"total_clicked":total_clicked,"total_replied":total_replied,"total_bounced":total_bounced,"total_meetings":total_meetings,"open_rate":round((total_opened/total_sent*100) if total_sent>0 else 0,1),"click_rate":round((total_clicked/total_sent*100) if total_sent>0 else 0,1),"reply_rate":round((total_replied/total_sent*100) if total_sent>0 else 0,1),"bounce_rate":round((total_bounced/total_sent*100) if total_sent>0 else 0,1)}

    @staticmethod
    async def get_campaign_performance(campaign_id, db: AsyncSession) -> dict:
        total_sent = (await db.execute(select(func.count(EmailLog.id)).where(EmailLog.campaign_id == campaign_id))).scalar()
        total_opened = (await db.execute(select(func.count(EmailLog.id)).where(and_(EmailLog.campaign_id == campaign_id, EmailLog.opened == True)))).scalar()
        total_clicked = (await db.execute(select(func.count(EmailLog.id)).where(and_(EmailLog.campaign_id == campaign_id, EmailLog.clicked == True)))).scalar()
        total_replied = (await db.execute(select(func.count(EmailLog.id)).where(and_(EmailLog.campaign_id == campaign_id, EmailLog.replied == True)))).scalar()
        time_series = []
        for i in range(30):
            date = datetime.now(timezone.utc) - timedelta(days=29-i)
            day_start = date.replace(hour=0,minute=0,second=0); day_end = date.replace(hour=23,minute=59,second=59)
            day_sent = (await db.execute(select(func.count(EmailLog.id)).where(and_(EmailLog.campaign_id == campaign_id, EmailLog.sent_at >= day_start, EmailLog.sent_at <= day_end)))).scalar()
            day_opened = (await db.execute(select(func.count(EmailLog.id)).where(and_(EmailLog.campaign_id == campaign_id, EmailLog.opened == True, EmailLog.opened_at >= day_start, EmailLog.opened_at <= day_end)))).scalar()
            time_series.append({"date":date.strftime("%Y-%m-%d"),"sent":day_sent,"opened":day_opened})
        return {"total_sent":total_sent,"total_opened":total_opened,"total_clicked":total_clicked,"total_replied":total_replied,"open_rate":round((total_opened/total_sent*100) if total_sent>0 else 0,1),"click_rate":round((total_clicked/total_sent*100) if total_sent>0 else 0,1),"reply_rate":round((total_replied/total_sent*100) if total_sent>0 else 0,1),"time_series":time_series}

    @staticmethod
    async def get_funnel_data(workspace_id, db: AsyncSession) -> dict:
        mine = EmailLog.workspace_id == workspace_id
        total_leads = (await db.execute(select(func.count(Lead.id)).where(Lead.workspace_id == workspace_id))).scalar()
        contacted = (await db.execute(select(func.count(func.distinct(EmailLog.lead_id))).where(mine))).scalar()
        opened = (await db.execute(select(func.count(func.distinct(EmailLog.lead_id))).where(mine, EmailLog.opened == True))).scalar()
        replied = (await db.execute(select(func.count(func.distinct(EmailLog.lead_id))).where(mine, EmailLog.replied == True))).scalar()
        meetings = (await db.execute(select(func.count(Meeting.id)).join(Lead, Lead.id == Meeting.lead_id).where(Lead.workspace_id == workspace_id))).scalar()
        return {"funnel":[{"stage":"Leads","count":total_leads},{"stage":"Contacted","count":contacted},{"stage":"Opened","count":opened},{"stage":"Replied","count":replied},{"stage":"Meetings","count":meetings}],"conversion_rates":{"contact_to_open":round((opened/contacted*100) if contacted>0 else 0,1),"open_to_reply":round((replied/opened*100) if opened>0 else 0,1),"reply_to_meeting":round((meetings/replied*100) if replied>0 else 0,1)}}
