"""
Medical RAG Platform — Database Connection
SQLAlchemy async engine + session factory for PostgreSQL + pgvector.

Week 13: Added tenant-scoped session context managers that inject the
         app.current_doctor_id Postgres session variable so RLS policies
         can enforce isolation at the DB engine level.

Two-engine design:
  - admin_engine / AsyncSessionLocal — uses superuser (karankadyan), bypasses RLS.
    Used by: Alembic, get_db_superadmin().
  - app_engine / AppSessionLocal — uses medical_app_user (non-superuser), RLS enforced.
    Used by: get_db_with_tenant(), all normal app routes.
"""
import uuid
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from config import get_settings

settings = get_settings()

# ── Admin Engine (superuser) — for migrations + superadmin panel ──────────────
engine = create_async_engine(
    settings.database_url,
    echo=settings.debug,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)

# ── App Engine (non-superuser) — RLS is enforced ──────────────────────────────
app_engine = create_async_engine(
    settings.app_database_url,
    echo=settings.debug,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
)

AppSessionLocal = async_sessionmaker(
    app_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


# ── Base Model ────────────────────────────────────────────────────────────────
class Base(DeclarativeBase):
    """All SQLAlchemy ORM models inherit from this base."""
    pass


# ── Dependency (no tenant context — for public/auth routes) ──────────────────
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that yields an async DB session WITHOUT tenant context.
    Use for auth routes, health checks, and super-admin routes.
    Uses the admin engine (no RLS).
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# ── Tenant-scoped session (Week 13: RLS injection via app engine) ─────────────
@asynccontextmanager
async def get_db_with_tenant(doctor_id: uuid.UUID):
    """
    Context manager that yields a DB session with the RLS session variable set.

    Uses the NON-SUPERUSER app_engine so Postgres RLS policies are enforced.
    Sets app.current_doctor_id so each query is automatically filtered to
    only this doctor's rows — even with no WHERE clause in the app code.

    Usage:
        async with get_db_with_tenant(doctor_id) as session:
            result = await session.execute(select(Chunk))  # RLS filters automatically
    """
    async with AppSessionLocal() as session:
        try:
            did_str = str(doctor_id).replace("'", "")  # UUIDs are safe; being defensive
            await session.execute(text(f"SET LOCAL app.current_doctor_id = '{did_str}'"))
            await session.execute(text("SET LOCAL app.is_superadmin = 'false'"))
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# ── Super-admin session (admin engine, bypasses RLS) ─────────────────────────
@asynccontextmanager
async def get_db_superadmin():
    """
    Context manager for super-admin operations. Uses the ADMIN engine (superuser)
    which naturally bypasses Postgres RLS — no need to set bypass flags.

    ONLY use in routes protected by require_superadmin dependency.
    """
    async with AsyncSessionLocal() as session:
        try:
            # Set superadmin flag for defense-in-depth
            await session.execute(text("SET LOCAL app.is_superadmin = 'true'"))
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# ── Generic context manager (for Celery tasks, scripts) ──────────────────────
@asynccontextmanager
async def get_db_context(doctor_id: Optional[uuid.UUID] = None):
    """
    Context manager for use outside FastAPI (e.g., Celery tasks, scripts).
    Optionally injects tenant context if doctor_id is provided.
    Uses app_engine when tenant context is provided (RLS enforced).
    Uses admin_engine for superadmin operations.
    """
    if doctor_id is not None:
        async with AppSessionLocal() as session:
            try:
                did_str = str(doctor_id).replace("'", "")
                await session.execute(text(f"SET LOCAL app.current_doctor_id = '{did_str}'"))
                await session.execute(text("SET LOCAL app.is_superadmin = 'false'"))
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()
    else:
        async with AsyncSessionLocal() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()
