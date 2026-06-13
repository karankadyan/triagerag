"""
Tenant Guard Middleware — Week 2 (Development Edition)
======================================================
Extracts the active doctor_id from the request and stores it on request.state.

In DEVELOPMENT (Weeks 1–12):
  Reads doctor_id from the `X-Doctor-ID` HTTP header.
  This allows testing multi-tenancy without a real login system.
  The dev seeded doctor ID is: 00000000-0000-0000-0000-000000000001

In PRODUCTION (Week 13+):
  This middleware will be upgraded to validate the JWT access token and
  extract doctor_id from the JWT payload. The header bypass will be removed.

Usage in route handlers:
  doctor_id = request.state.doctor_id  # type: uuid.UUID | None

Routes that REQUIRE a doctor context should use the `require_doctor` dependency:
  from middleware.tenant_guard import require_doctor
"""
import uuid
import logging
from typing import Optional

from fastapi import Depends, HTTPException, Request, status

logger = logging.getLogger(__name__)

# ── Dev Doctor ID — used when running the verification script ─────────────────
DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"

# ── Routes that skip tenant resolution ───────────────────────────────────────
# Health checks and the root endpoint don't need a doctor context
SKIP_PATHS = {"/", "/health", "/health/db", "/docs", "/redoc", "/openapi.json"}


class TenantMiddleware:
    """
    ASGI middleware that resolves the active doctor_id on every request.
    Stores result on request.state.doctor_id (None if not provided).

    Does NOT raise an error if the header is missing — that's left to individual
    route dependencies so that public routes (health checks, patient chat) can
    handle missing tenant context gracefully.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            request = Request(scope, receive)
            doctor_id = self._resolve_doctor_id(request)
            scope.setdefault("state", {})["doctor_id"] = doctor_id

            if doctor_id:
                logger.debug("Tenant resolved: doctor_id=%s", doctor_id)

        await self.app(scope, receive, send)

    def _resolve_doctor_id(self, request: Request) -> Optional[uuid.UUID]:
        """
        Priority order:
        1. X-Doctor-ID header  (dev bypass — removed in Week 13)
        2. JWT token           (will be implemented in Week 13)
        """
        # Skip resolution for system paths
        if request.url.path in SKIP_PATHS:
            return None

        raw = request.headers.get("X-Doctor-ID")
        if raw:
            try:
                return uuid.UUID(raw)
            except ValueError:
                logger.warning("Invalid X-Doctor-ID header value: %s", raw)
                return None

        return None


# ── FastAPI Dependencies ───────────────────────────────────────────────────────

def get_doctor_id(request: Request) -> Optional[uuid.UUID]:
    """
    Returns the resolved doctor_id from request state, or None.
    Use this dependency on routes where tenant context is optional.
    """
    return getattr(request.state, "doctor_id", None)


def require_doctor(request: Request) -> uuid.UUID:
    """
    FastAPI dependency that enforces a valid doctor_id is present.
    Raises HTTP 400 if X-Doctor-ID header is missing or invalid.

    Usage:
        @router.get("/documents")
        async def list_docs(doctor_id: uuid.UUID = Depends(require_doctor)):
            ...
    """
    doctor_id: Optional[uuid.UUID] = getattr(request.state, "doctor_id", None)

    if doctor_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "MISSING_TENANT_CONTEXT",
                "message": (
                    "No doctor context found. "
                    "In development, pass the X-Doctor-ID header. "
                    f"Dev doctor ID: {DEV_DOCTOR_ID}"
                ),
            },
        )
    return doctor_id
