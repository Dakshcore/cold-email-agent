"""Review before sending.

Every campaign email waits in the review queue for a person to approve it. A campaign can allow auto-send,
and even then an email goes out unreviewed only when the mailbox it would leave from has proven itself:
at least AUTO_SEND_MIN_SENDS campaign emails sent from it, and a bounce rate below AUTO_SEND_MAX_BOUNCE_RATE
among the most recent of them. A new mailbox therefore starts with every email reviewed, and a mailbox that
starts to bounce goes back to review by itself.
"""
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.models.email_log import EmailLog

ALWAYS = "always"
UNLESS_TRUSTED = "unless_trusted"


class HeldForReview(Exception):
    """Nothing was sent: this email needs a person's approval first."""
    def __init__(self, sender: str, reason: str):
        super().__init__(reason); self.sender = sender; self.reason = reason


class QueuedForReview(Exception):
    """The email was written and put in the review queue instead of being sent."""
    def __init__(self, review_id, reason: str):
        super().__init__(reason); self.review_id = review_id; self.reason = reason


def judge(sent: int, bounces: int, min_sends: int | None = None, max_rate: float | None = None) -> dict:
    """Trust verdict from a mailbox's recent campaign sends."""
    min_sends = settings.auto_send_min_sends if min_sends is None else min_sends
    max_rate = settings.auto_send_max_bounce_rate if max_rate is None else max_rate
    rate = bounces / sent if sent else 0.0
    if sent < min_sends: reason = f"{sent} of {min_sends} reviewed sends needed before auto-send"
    elif rate >= max_rate: reason = f"bounce rate {rate:.1%} over the last {sent} sends is not below {max_rate:.1%}"
    else: reason = ""
    return {"sent": sent, "bounces": bounces, "bounce_rate": round(rate, 4), "trusted": not reason, "reason": reason,
            "min_sends": min_sends, "max_bounce_rate": max_rate}


async def sender_record(sender: str, db: AsyncSession) -> dict:
    """The verdict for one sending address, over its most recent AUTO_SEND_MIN_SENDS campaign emails
    (at least one when the minimum is zero). An email counts once the mail server accepted it or bounced it."""
    window = max(settings.auto_send_min_sends, 1)
    recent = (select(EmailLog.bounced).where(func.lower(EmailLog.sent_from) == (sender or "").lower(), EmailLog.campaign_id.isnot(None),
              EmailLog.message_id.isnot(None) | (EmailLog.bounced == True)).order_by(EmailLog.sent_at.desc()).limit(window).subquery())
    sent, bounces = (await db.execute(select(func.count(), func.count().filter(recent.c.bounced == True)).select_from(recent))).one()
    return judge(int(sent or 0), int(bounces or 0))


async def check(sender: str, mode: str | None, db: AsyncSession):
    """Raise HeldForReview unless this email may go out now without a person looking at it."""
    if not mode: return
    if mode == ALWAYS: raise HeldForReview(sender, "this campaign sends only reviewed emails")
    record = await sender_record(sender, db)
    if not record["trusted"]: raise HeldForReview(sender, f"{sender} is not trusted yet: {record['reason']}")
