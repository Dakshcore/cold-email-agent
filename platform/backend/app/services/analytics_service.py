"""Honest analytics.

- Click rate is the main engagement figure: human clicks over delivered emails. Clicks by mail security
  scanners and scripts are left out (app/services/tracking_service.py).
- Reply rate counts leads, not emails: leads who answered, over leads who got at least one delivered email.
  Out-of-office auto-replies are not answers; they are counted on their own.
- Open rate is an estimate. Apple Mail loads images for the reader and its opens cannot be told apart from a
  person's, so they are left out together with scripts. Raw counts are kept next to it.
- Emails sent before open and click events were recorded (before migration 0005) have no events: their opens
  and clicks are shown as unclassified, never as human.
"""
from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_, exists, cast, Date
from app.models.lead import Lead
from app.models.email_log import EmailLog
from app.models.meeting import Meeting
from app.models.tracking import TrackingEvent


def pct(part, whole) -> float:
    return round(part / whole * 100, 1) if whole else 0.0


def _has_events(kind: str):
    return exists().where(TrackingEvent.email_log_id == EmailLog.id, TrackingEvent.kind == kind)


async def engagement(db: AsyncSession, *where) -> dict:
    sent = EmailLog.message_id.isnot(None)
    delivered = and_(sent, EmailLog.bounced == False)
    real_reply = and_(EmailLog.replied == True, func.coalesce(EmailLog.reply_class, "") != "out_of_office")
    ooo = and_(EmailLog.replied == True, EmailLog.reply_class == "out_of_office")
    count = lambda cond: func.count(EmailLog.id).filter(cond)
    row = (await db.execute(select(
        count(sent), count(sent | (EmailLog.bounced == True)), count(EmailLog.bounced == True), count(delivered),
        count(and_(delivered, EmailLog.human_clicked == True)), count(and_(delivered, EmailLog.clicked == True)),
        count(and_(delivered, EmailLog.clicked == True, EmailLog.human_clicked == False, _has_events("click"))),
        count(and_(delivered, EmailLog.clicked == True, ~_has_events("click"))),
        count(and_(delivered, EmailLog.human_opened == True)), count(and_(delivered, EmailLog.opened == True)),
        count(and_(delivered, EmailLog.opened == True, EmailLog.human_opened == False, _has_events("open"))),
        count(and_(delivered, EmailLog.opened == True, ~_has_events("open"))),
        func.count(func.distinct(EmailLog.lead_id)).filter(delivered),
    ).where(*where))).one()
    (n_sent, attempts, bounced, n_delivered, human_clicked, raw_clicked, machine_clicked, unclassified_clicked,
     human_opened, raw_opened, machine_opened, unclassified_opened, leads_delivered) = row
    # Per lead: a real answer, or only out-of-office replies.
    per_lead = select(EmailLog.lead_id, func.bool_or(real_reply).label("real"), func.bool_or(ooo).label("away")).where(sent, *where).group_by(EmailLog.lead_id).subquery()
    leads_replied, leads_only_away = (await db.execute(select(func.count().filter(per_lead.c.real == True),
        func.count().filter(and_(per_lead.c.away == True, per_lead.c.real == False))).select_from(per_lead))).one()
    return {
        "primary_metric": "click_rate",
        "total_sent": n_sent, "total_bounced": bounced, "total_delivered": n_delivered,
        "click_rate": pct(human_clicked, n_delivered), "human_clicks": human_clicked, "raw_clicks": raw_clicked,
        "machine_clicks": machine_clicked, "unclassified_clicks": unclassified_clicked,
        "reply_rate": pct(leads_replied, leads_delivered), "leads_delivered": leads_delivered, "leads_replied": leads_replied,
        "out_of_office_only": leads_only_away,
        "open_rate_estimated": pct(human_opened, n_delivered), "human_opens": human_opened, "raw_opens": raw_opened,
        "machine_opens": machine_opened, "unclassified_opens": unclassified_opened,
        "bounce_rate": pct(bounced, attempts),
    }


class AnalyticsService:
    @staticmethod
    async def get_dashboard_stats(workspace_id, db: AsyncSession) -> dict:
        total_leads = (await db.execute(select(func.count(Lead.id)).where(Lead.workspace_id == workspace_id))).scalar()
        total_meetings = (await db.execute(select(func.count(Meeting.id)).join(Lead, Lead.id == Meeting.lead_id).where(Lead.workspace_id == workspace_id))).scalar()
        return {"total_leads": total_leads, "total_meetings": total_meetings, **await engagement(db, EmailLog.workspace_id == workspace_id)}

    @staticmethod
    async def get_campaign_performance(campaign_id, db: AsyncSession) -> dict:
        stats = await engagement(db, EmailLog.campaign_id == campaign_id)
        start = (datetime.now(timezone.utc) - timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
        async def per_day(column, *cond):
            day = cast(func.timezone("UTC", column), Date)
            rows = (await db.execute(select(day, func.count(EmailLog.id)).where(EmailLog.campaign_id == campaign_id, column >= start, *cond).group_by(day))).all()
            return {d.isoformat(): n for d, n in rows}
        sent = await per_day(EmailLog.sent_at, EmailLog.message_id.isnot(None))
        clicked = await per_day(EmailLog.human_clicked_at, EmailLog.human_clicked == True)
        opened = await per_day(EmailLog.human_opened_at, EmailLog.human_opened == True)
        days = [(start + timedelta(days=i)).date().isoformat() for i in range(30)]
        stats["time_series"] = [{"date": d, "sent": sent.get(d, 0), "clicked": clicked.get(d, 0), "opened_estimated": opened.get(d, 0)} for d in days]
        return stats

    @staticmethod
    async def get_funnel_data(workspace_id, db: AsyncSession) -> dict:
        s = await engagement(db, EmailLog.workspace_id == workspace_id)
        mine = and_(EmailLog.workspace_id == workspace_id, EmailLog.message_id.isnot(None), EmailLog.bounced == False)
        total_leads = (await db.execute(select(func.count(Lead.id)).where(Lead.workspace_id == workspace_id))).scalar()
        clicked = (await db.execute(select(func.count(func.distinct(EmailLog.lead_id))).where(mine, EmailLog.human_clicked == True))).scalar()
        meetings = (await db.execute(select(func.count(Meeting.id)).join(Lead, Lead.id == Meeting.lead_id).where(Lead.workspace_id == workspace_id))).scalar()
        contacted, replied = s["leads_delivered"], s["leads_replied"]
        return {"funnel": [{"stage": "Leads", "count": total_leads}, {"stage": "Delivered", "count": contacted}, {"stage": "Clicked", "count": clicked},
                           {"stage": "Replied", "count": replied}, {"stage": "Meetings", "count": meetings}],
                "conversion_rates": {"delivered_to_click": pct(clicked, contacted), "delivered_to_reply": pct(replied, contacted), "reply_to_meeting": pct(meetings, replied)},
                "out_of_office_only": s["out_of_office_only"]}
