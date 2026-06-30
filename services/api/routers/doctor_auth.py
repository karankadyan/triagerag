"""
Doctor Auth Router — Week 13
==============================
JWT-based authentication for doctor accounts.

Endpoints:
  POST /api/v1/auth/doctor/login    — email + password → access + refresh tokens
  POST /api/v1/auth/doctor/refresh  — refresh token → new access token
  POST /api/v1/auth/doctor/logout   — invalidate refresh token in Redis
  GET  /api/v1/auth/doctor/me       — return current doctor info from token

Token storage:
  - access_token  : client-side (Authorization header or httpOnly cookie)
  - refresh_token : Redis hash: doctor:refresh:{doctor_id}  (TTL 30 days)

Development:
  A dev doctor account is seeded at startup. To create a proper hashed password:
    POST /api/v1/auth/doctor/setup-dev  (only available when DEBUG=true)
"""
import logging
import uuid
from datetime import timedelta
from typing import Optional

import redis.asyncio as aioredis
from fastapi import APIRouter, Cookie, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import select

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/auth/doctor", tags=["Doctor Auth"])

REFRESH_TTL = int(timedelta(days=30).total_seconds())


# ── Redis helper ──────────────────────────────────────────────────────────────
async def _get_redis() -> aioredis.Redis:
    from config import get_settings
    return await aioredis.from_url(get_settings().redis_url, decode_responses=True)


# ── Schemas ───────────────────────────────────────────────────────────────────

class DoctorLoginBody(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    doctor_id: str
    is_superadmin: bool = False


class DoctorInfo(BaseModel):
    doctor_id: str
    email: str
    name: str
    slug: str
    is_active: bool
    is_suspended: bool
    is_superadmin: bool


class RefreshBody(BaseModel):
    refresh_token: str


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/login", response_model=TokenResponse)
async def doctor_login(body: DoctorLoginBody, response: Response):
    """
    Authenticate a doctor with email + password.
    Returns JWT access + refresh tokens.

    In development the seeded dev doctor uses password 'devpassword'.
    """
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.doctor import Doctor
    from utils.jwt_utils import verify_password, create_doctor_tokens

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Doctor).where(Doctor.email == body.email)
        )
        doctor = result.scalar_one_or_none()

    if doctor is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    # Dev account bypass: password_hash may be 'not-a-real-hash-dev-only'
    from config import get_settings
    settings = get_settings()
    is_dev_account = doctor.password_hash == "not-a-real-hash-dev-only"
    if is_dev_account and settings.debug:
        # In dev mode, accept 'devpassword' for the seeded dev doctor
        if body.password != "devpassword":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password. Dev hint: use 'devpassword'.",
            )
    elif not verify_password(body.password, doctor.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not doctor.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is inactive.",
        )

    is_suspended = getattr(doctor, "is_suspended", False)
    if is_suspended:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account has been suspended.",
        )

    # Determine super-admin status
    is_superadmin = getattr(doctor, "is_superadmin", False)

    tokens = create_doctor_tokens(doctor.id, is_superadmin=is_superadmin)

    # Store refresh token hash in Redis
    redis = await _get_redis()
    try:
        await redis.setex(
            f"doctor:refresh:{doctor.id}",
            REFRESH_TTL,
            tokens["refresh_token"],
        )
    finally:
        await redis.aclose()

    # Set access token as httpOnly cookie (convenient for admin portal)
    response.set_cookie(
        key="doctor_access_token",
        value=tokens["access_token"],
        max_age=tokens["expires_in"],
        httponly=True,
        samesite="lax",
        secure=False,  # set True in production
    )

    logger.info("Doctor logged in: %s (id=%s)", body.email, doctor.id)

    return TokenResponse(
        access_token=tokens["access_token"],
        refresh_token=tokens["refresh_token"],
        token_type="bearer",
        expires_in=tokens["expires_in"],
        doctor_id=str(doctor.id),
        is_superadmin=is_superadmin,
    )


@router.post("/refresh", response_model=TokenResponse)
async def doctor_refresh(body: RefreshBody):
    """Exchange a valid refresh token for a new access token."""
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from utils.jwt_utils import decode_doctor_token, create_access_token

    payload = decode_doctor_token(body.refresh_token, expected_type="refresh")
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token.",
        )

    # Verify refresh token is still in Redis (not revoked)
    redis = await _get_redis()
    try:
        stored = await redis.get(f"doctor:refresh:{payload.doctor_id}")
        if stored != body.refresh_token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token revoked or not found.",
            )
    finally:
        await redis.aclose()

    new_access = create_access_token(payload.doctor_id, is_superadmin=payload.is_superadmin)
    return TokenResponse(
        access_token=new_access,
        refresh_token=body.refresh_token,  # keep existing refresh token
        token_type="bearer",
        expires_in=60 * 60,
        doctor_id=str(payload.doctor_id),
        is_superadmin=payload.is_superadmin,
    )


@router.post("/logout")
async def doctor_logout(
    response: Response,
    doctor_access_token: Optional[str] = Cookie(default=None),
):
    """Invalidate the refresh token and clear auth cookie."""
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from utils.jwt_utils import decode_doctor_token

    token = doctor_access_token
    if token:
        payload = decode_doctor_token(token)
        if payload:
            redis = await _get_redis()
            try:
                await redis.delete(f"doctor:refresh:{payload.doctor_id}")
            finally:
                await redis.aclose()

    response.delete_cookie("doctor_access_token")
    return {"message": "Logged out."}


@router.get("/me", response_model=DoctorInfo)
async def doctor_me(
    request: Request,
    doctor_access_token: Optional[str] = Cookie(default=None),
):
    """Return info about the currently authenticated doctor."""
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.doctor import Doctor
    from utils.jwt_utils import decode_doctor_token

    # Try cookie first, then Authorization header
    token = doctor_access_token
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:]

    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated.")

    payload = decode_doctor_token(token)
    if payload is None:
        raise HTTPException(status_code=401, detail="Invalid or expired token.")

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Doctor).where(Doctor.id == payload.doctor_id)
        )
        doctor = result.scalar_one_or_none()

    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found.")

    return DoctorInfo(
        doctor_id=str(doctor.id),
        email=doctor.email,
        name=doctor.name,
        slug=doctor.slug,
        is_active=doctor.is_active,
        is_suspended=getattr(doctor, "is_suspended", False),
        is_superadmin=getattr(doctor, "is_superadmin", False),
    )
