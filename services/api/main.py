"""
Medical RAG Platform — FastAPI Application Entry Point

Week 1:  health check + CORS + basic app structure
Week 2:  tenant middleware + /api/v1/debug/tenant route + ORM model loading
Week 4:  ingest router (upload, status, similarity search)
Week 5:  documents router (upload/list/status/delete) + chat router (RAG Q&A)
Week 10: admin routers — settings, audit-logs, review-queue
Week 12: patient auth router (magic-link) + CORS for patient portal (port 3002)
Week 13: doctor JWT auth router + super-admin router + RLS tenant hardening
"""
import time
import uuid
from contextlib import asynccontextmanager
from typing import Optional

import structlog
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from config import get_settings
from database import engine
from middleware.tenant_guard import TenantMiddleware, get_doctor_id, require_doctor
from middleware.logging_middleware import TracingMiddleware, configure_structlog

settings = get_settings()
logger = structlog.get_logger()


# ── Lifespan ─────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown events."""
    # Configure structlog JSON output with trace_id (Week 17, Issue 21)
    configure_structlog()

    # Import all models here so SQLAlchemy registers them against Base.metadata
    import models  # noqa: F401

    logger.info(
        "startup",
        app=settings.app_name,
        llm_provider=settings.llm_provider,
        ollama_model=settings.ollama_chat_model,
        embed_model=settings.ollama_embed_model,
    )
    yield
    await engine.dispose()
    logger.info("shutdown", app=settings.app_name)


# ── App ───────────────────────────────────────────────────────────────────────
app = FastAPI(
    title=settings.app_name,
    version=settings.api_version,
    description="Multi-tenant Medical RAG Platform API — Local Dev Edition",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# ── Routers ───────────────────────────────────────────────────────────────────
from routers.ingest import router as ingest_router          # noqa: E402
from routers.documents import router as documents_router    # noqa: E402
from routers.chat import router as chat_router              # noqa: E402
# Week 10: admin API routers
from routers.settings import router as settings_router      # noqa: E402
from routers.audit_logs import router as audit_logs_router  # noqa: E402
from routers.review_queue import router as review_queue_router  # noqa: E402
# Week 12: patient auth
from routers.auth import router as auth_router              # noqa: E402
# Week 13: doctor JWT auth + super-admin panel
from routers.doctor_auth import router as doctor_auth_router  # noqa: E402
from routers.superadmin import router as superadmin_router    # noqa: E402

app.include_router(ingest_router)
app.include_router(documents_router)
app.include_router(chat_router)
app.include_router(settings_router)
app.include_router(audit_logs_router)
app.include_router(review_queue_router)
app.include_router(auth_router)
app.include_router(doctor_auth_router)
app.include_router(superadmin_router)

# ── Middleware ────────────────────────────────────────────────────────────────
# Order matters — added outermost first (last to execute on request, first on response):
#   1. TracingMiddleware — generates trace_id, binds structlog context (outermost)
#   2. TenantMiddleware — extracts doctor_id from headers
#   3. CORSMiddleware — innermost (runs before any app code)
app.add_middleware(TracingMiddleware)
app.add_middleware(TenantMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Health Checks ─────────────────────────────────────────────────────────────
@app.get("/health", tags=["System"])
async def health_check():
    """Basic liveness check."""
    return {
        "status": "healthy",
        "app": settings.app_name,
        "api_version": settings.api_version,
        "llm_provider": settings.llm_provider,
        "ollama_model": settings.ollama_chat_model,
        "embed_model": settings.ollama_embed_model,
        "storage_backend": settings.storage_backend,
    }


@app.get("/health/db", tags=["System"])
async def health_db():
    """DB liveness check — executes a lightweight query against PostgreSQL."""
    from sqlalchemy import text
    from database import AsyncSessionLocal

    start = time.monotonic()
    try:
        async with AsyncSessionLocal() as session:
            result = await session.execute(text("SELECT 1"))
            result.fetchone()
        latency_ms = int((time.monotonic() - start) * 1000)
        return {"status": "healthy", "db": "connected", "latency_ms": latency_ms}
    except Exception as e:
        return {"status": "unhealthy", "db": "error", "detail": str(e)}


# ── Root ──────────────────────────────────────────────────────────────────────
@app.get("/", tags=["System"])
async def root():
    return {
        "message": "Medical RAG Platform API",
        "docs": "/docs",
        "health": "/health",
    }


# ── Debug Routes (development only — remove before production) ─────────────────
@app.get("/api/v1/debug/tenant", tags=["Debug"])
async def debug_tenant(
    request: Request,
    doctor_id: uuid.UUID = Depends(require_doctor),
):
    """
    Week 2 verification endpoint.
    Returns the resolved tenant context from the X-Doctor-ID header.
    Also queries the DB to confirm the doctor exists.

    Test with:
      curl -H "X-Doctor-ID: 00000000-0000-0000-0000-000000000001" \\
           http://localhost:8000/api/v1/debug/tenant
    """
    from sqlalchemy import select
    from database import AsyncSessionLocal
    from models import Doctor

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Doctor.name, Doctor.slug, Doctor.llm_model, Doctor.is_active)
            .where(Doctor.id == doctor_id)
        )
        row = result.first()

    if not row:
        return {
            "tenant_resolved": True,
            "doctor_id": str(doctor_id),
            "warning": "Doctor ID resolved from header but NOT found in database",
        }

    return {
        "tenant_resolved": True,
        "doctor_id": str(doctor_id),
        "doctor_name": row.name,
        "doctor_slug": row.slug,
        "llm_model": row.llm_model,
        "is_active": row.is_active,
    }


@app.get("/api/v1/debug/no-tenant", tags=["Debug"])
async def debug_no_tenant(doctor_id: Optional[uuid.UUID] = Depends(get_doctor_id)):
    """
    Shows behavior when X-Doctor-ID header is NOT required (optional tenant).
    Used to test routes that allow anonymous access.
    """
    return {
        "doctor_id": str(doctor_id) if doctor_id else None,
        "has_tenant": doctor_id is not None,
    }
