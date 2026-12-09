import asyncio
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from app.config import settings

engine = create_async_engine(settings.database_url, echo=False)
async_session = async_sessionmaker(engine, expire_on_commit=False)

class Base(DeclarativeBase):
    pass

async def get_db():
    async with async_session() as session:
        yield session

def run_task(coro_fn):
    """Run an async task body from a sync Celery task. Pooled connections belong to the
    event loop that opened them, so drop them before this loop closes."""
    async def _main():
        try: return await coro_fn()
        finally: await engine.dispose()
    return asyncio.run(_main())
