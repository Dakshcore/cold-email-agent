"""Alembic set-up. Uses the app's own DATABASE_URL and models, over the async driver."""
import asyncio
from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine
from app.config import settings
from app.database import Base
import app.models  # noqa: F401  (importing registers every table on Base.metadata)

target_metadata = Base.metadata

def run_offline():
    context.configure(url=settings.database_url, target_metadata=target_metadata, literal_binds=True, compare_type=True)
    with context.begin_transaction(): context.run_migrations()

def _migrate(connection):
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction(): context.run_migrations()

async def run_online():
    engine = create_async_engine(settings.database_url)
    async with engine.connect() as connection: await connection.run_sync(_migrate)
    await engine.dispose()

if context.is_offline_mode(): run_offline()
else: asyncio.run(run_online())
