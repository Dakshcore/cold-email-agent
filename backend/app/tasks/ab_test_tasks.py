import asyncio
from celery import shared_task
from app.tasks.celery_app import celery_app
from app.database import async_session, run_task
from app.models.ab_test import ABTest
from app.services.ab_testing_service import ABTestingService
from sqlalchemy import select

@celery_app.task
def check_ab_test_winners():
    async def _run():
        async with async_session() as db:
            result = await db.execute(select(ABTest).where(ABTest.status == "running"))
            for test in result.scalars().all(): await ABTestingService.check_winner(test.id, db)
    run_task(_run)
