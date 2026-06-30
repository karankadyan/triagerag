"""
Tenant Guard Middleware — Week 13 (Production Edition)
=======================================================
Resolves the active doctor_id on every request and enforces tenant isolation.

Auth resolution priority (first match wins):
  1. Authorization: Bearer <access_token>  — doctor JWT (Week 13+)
  2. X-Doctor-ID header                    — dev bypass (kept for dev convenience,
                                             remove before public launch)

The middleware does NOT raise errors — individual route dependencies (require_doctor,
require_superadmin) handle access control so that public routes remain accessible.

Week 13 additions:
  - JWT verification via decode_doctor_token
  - is_superadmin flag propagated to request.state
  - require_superadmin dependency
"""
import uuid
import logging
from typing import Optional

from fastapi import Depends, HTTPException, Request, status

logger = logging.getLogger(__name__)

# ── Dev Doctor ID ─────────────────────────────────────────────────────────────
DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"

# ── Routes that skip tenant resolution ───────────────────────────────────────
SKIP_PATHS = {"/", "/health", "/health/db", "/docs", "/redoc", "/openapi.json"}


class TenantMiddleware:
    """
    ASGI middleware that resolves the active doctor_id on every request.
    Stores result on request.state.doctor_id and request.state.is_superadmin.

    Does NOT raise errors — leave that to individual dependencies.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            request = Request(scope, receive)
            doctor_id, is_superadmin = self._resolve_doctor(request)
            scope.setdefault("state", {})["doctor_id"] = doctor_id
            scope.setdefault("state", {})["is_superadmin"] = is_superadmin

            if doctor_id:
                logger.debug(
                    "Tenant resolved: doctor_id=%s is_superadmin=%s",
                    doctor_id, is_superadmin,
                )

        await self.app(scope, receive, send)

    def _resolve_doctor(self, request: Request) -> tuple[Optional[uuid.UUID], bool]:
        """
        Returns (doctor_id | None, is_superadmin).

        Priority:
        1. Bearer JWT token (production auth)
        2. X-Doctor-ID header (dev convenience)
        """
        if request.url.path in SKIP_PATHS:
            return None, False

        # ── 1. JWT Bearer token ────────────────────────────────────────────────
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            raw_token = auth_header[7:]
            try:
                from utils.jwt_utils import decode_doctor_token
                payload = decode_doctor_token(raw_token)
                if payload is not None:
                    return payload.doctor_id, payload.is_superadmin
            except Exception as e:
                logger.warning("JWT decode error: %s", e)

        # ── 2. X-Doctor-ID header (dev bypass) ────────────────────────────────
        raw = request.headers.get("X-Doctor-ID")
        if raw:
            try:
                return uuid.UUID(raw), False
            except ValueError:
                logger.warning("Invalid X-Doctor-ID header: %s", raw)

        return None, False


# ── FastAPI Dependencies ───────────────────────────────────────────────────────

def get_doctor_id(request: Request) -> Optional[uuid.UUID]:
    """Returns doctor_id from request state, or None (optional tenant)."""
    return getattr(request.state, "doctor_id", None)


def get_is_superadmin(request: Request) -> bool:
    """Returns is_superadmin flag from request state."""
    return getattr(request.state, "is_superadmin", False)


def require_doctor(request: Request) -> uuid.UUID:
    """
    FastAPI dependency: enforces a valid doctor_id.
    Raises HTTP 401 if no valid token is present.
    """
    doctor_id: Optional[uuid.UUID] = getattr(request.state, "doctor_id", None)

    if doctor_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error": "UNAUTHORIZED",
                "message": (
                    "Doctor authentication required. "
                    "Include a valid Bearer token (from POST /api/v1/auth/doctor/login) "
                    "or X-Doctor-ID header in development."
                ),
            },
            headers={"WWW-Authenticate": "Bearer"},
        )
    return doctor_id


def require_superadmin(request: Request) -> uuid.UUID:
    """
    FastAPI dependency: enforces super-admin privileges.
    Raises HTTP 403 if the caller is not a super-admin.
    """
    doctor_id: Optional[uuid.UUID] = getattr(request.state, "doctor_id", None)
    is_superadmin: bool = getattr(request.state, "is_superadmin", False)

    if doctor_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "UNAUTHORIZED", "message": "Authentication required."},
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "FORBIDDEN", "message": "Super-admin access required."},
        )

    return doctor_id
