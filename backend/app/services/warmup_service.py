import random, asyncio
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.mailbox import Mailbox
from app.services.sender_service import SenderService
from app.config import settings

class WarmupService:
    @staticmethod
    def seed_addresses() -> list[str]:
        return [a.strip() for a in settings.warmup_seed_addresses.split(",") if a.strip()]

    @staticmethod
    async def warmup_mailbox(mailbox: Mailbox, db: AsyncSession):
        current_day = (datetime.now(timezone.utc) - mailbox.created_at).days
        max_emails = min(2 + current_day, 50); sent = 0
        for seed in WarmupService.seed_addresses()[:max_emails]:
            subject = f"Re: {random.choice(['Meeting follow-up', 'Quick question', 'Your request'])}"
            body = "Hi,\n\nJust checking in on this. Let me know if you have any questions.\n\nBest"
            class DummyLead: email = seed; id = None; workspace_id = mailbox.workspace_id; do_not_contact = False; status = None
            try: await SenderService.send_email(DummyLead(), None, subject, f"<p>{body}</p>", body, db); sent += 1
            except: pass
            await asyncio.sleep(random.randint(60, 300))
        return sent
