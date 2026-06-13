"""
Alembic env.py — Async-compatible migration environment
========================================================
Configured for SQLAlchemy async (asyncpg driver) + pgvector.

Key design decisions:
- Database URL is read from Settings (never hardcoded in alembic.ini)
- All ORM models are imported so autogenerate can detect table changes
- pgvector's Vector type is registered so Alembic recognises it
- Uses run_async_migrations for async engine compatibility
"""
import asyncio
import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

# ── Make services/api importable ──────────────────────────────────────────────
# Alembic runs from services/api/, so modules are already on the path.
# This sys.path manipulation ensures it works when called from the project root.
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

# ── Import app modules ────────────────────────────────────────────────────────
from config import get_settings           # noqa: E402
from database import Base                 # noqa: E402

# Import ALL models so they register against Base.metadata
# Alembic autogenerate compares Base.metadata to the live DB schema
import models  # noqa: F401, E402

# Register pgvector types so Alembic can render Vector columns in migrations
from pgvector.sqlalchemy import Vector    # noqa: F401, E402

settings = get_settings()

# ── Alembic Config ────────────────────────────────────────────────────────────
config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Point Alembic at our metadata (used by autogenerate)
target_metadata = Base.metadata

# Build the database URL (sync driver for Alembic — it handles async internally)
# asyncpg URL → replace with psycopg2-style for Alembic's sync connection
db_url = settings.database_url.replace(
    "postgresql+asyncpg://", "postgresql+psycopg2://"
)
config.set_main_option("sqlalchemy.url", db_url)


# ── Offline migrations (generate SQL without connecting to DB) ────────────────
def run_migrations_offline() -> None:
    """Generate SQL migration script without a live DB connection."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


# ── Online migrations (connect to DB and apply) ───────────────────────────────
def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,  # Detect column type changes
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations using an async engine (asyncpg driver)."""
    # Use async URL for the actual connection
    async_url = settings.database_url
    connectable = async_engine_from_config(
        {"sqlalchemy.url": async_url},
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,  # No connection pooling in migrations
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


# ── Entry point ───────────────────────────────────────────────────────────────
if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
