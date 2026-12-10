import asyncio

from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context
from app.core.config import get_settings
from app.core.db import Base
from app.models import accounts, providers, reader, reports, schedules, sharing, sources, wall  # noqa: F401

LOCK = text("SELECT pg_advisory_xact_lock(113013, 1)")


def include_name(name, type_, parent_names):
    # 基线 20 张表先于各功能的 ORM 映射。仅比较已声明模型。
    return type_ != "table" or parent_names["schema_qualified_table_name"] in Base.metadata.tables


def run_migrations(connection=None):
    options = (
        {"connection": connection}
        if connection is not None
        else {"url": "postgresql+asyncpg://", "literal_binds": True}
    )
    context.configure(
        **options,
        target_metadata=Base.metadata,
        include_name=include_name,
    )
    with context.begin_transaction():
        context.execute(LOCK)
        context.run_migrations()


async def run_online():
    engine = create_async_engine(
        get_settings().database_url.get_secret_value(),
        poolclass=pool.NullPool,
        hide_parameters=True,
    )
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_migrations()
else:
    asyncio.run(run_online())
