"""
Patient Auth Router — Week 12
==============================
Magic-link authentication for patients.

In local development, magic links are:
  1. Logged to the FastAPI console (INFO level)
  2. Returned in the API response body for easy testing

Endpoints:
  POST /api/v1/auth/register   — create account + send magic link
  POST /api/v1/auth/login      — request magic link for existing account
  GET  /api/v1/auth/verify     — exchange magic token for session cookie
  GET  /api/v1/auth/me         — return current patient from session cookie
  POST /api/v1/auth/logout     — invalidate session cookie

Redis key schema:
  magic_token:{token}          → email            (TTL: 15 min)
  session:{session_token}      → patient_id (str) (TTL: 30 days)
"""
import logging
import secrets
import uuid
from datetime import timedelta
from typing import Optional

import redis.asyncio as aioredis
from fastapi import APIRouter, Cookie, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import select

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/auth", tags=["Patient Auth"])

# ── Constants ─────────────────────────────────────────────────────────────────
MAGIC_TOKEN_TTL = int(timedelta(minutes=15).total_seconds())  # 900 s
SESSION_TTL     = int(timedelta(days=30).total_seconds())      # 2592000 s
PATIENT_PORTAL  = "http://localhost:3002"


# ── Redis helper ──────────────────────────────────────────────────────────────
async def get_redis() -> aioredis.Redis:
    from config import get_settings
    settings = get_settings()
    return await aioredis.from_url(settings.redis_url, decode_responses=True)


# ── Schemas ───────────────────────────────────────────────────────────────────
class EmailBody(BaseModel):
    email: EmailStr


class MagicLinkResponse(BaseModel):
    message: str
    # dev-only: returned in response so tests can click the link without SMTP
    magic_link: str


class PatientInfo(BaseModel):
    patient_id: str
    email: str
    is_verified: bool


# ── Helpers ───────────────────────────────────────────────────────────────────
async def _get_or_create_patient(email: str) -> "Patient":
    """Return existing patient or create a new one."""
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.patient import Patient

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Patient).where(Patient.email == email)
        )
        patient = result.scalar_one_or_none()

        if patient is None:
            patient = Patient(email=email, is_verified=False)
            session.add(patient)
            await session.commit()
            await session.refresh(patient)
            logger.info("New patient created: %s", email)
        
        return patient


async def _create_magic_link(email: str) -> str:
    """Store a magic token in Redis and return the full verification URL."""
    token = secrets.token_urlsafe(32)
    redis = await get_redis()
    try:
        await redis.setex(f"magic_token:{token}", MAGIC_TOKEN_TTL, email)
    finally:
        await redis.aclose()

    link = f"{PATIENT_PORTAL}/verify?token={token}"
    logger.info("🔗 Magic link for %s  →  %s", email, link)
    return link


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/register", response_model=MagicLinkResponse)
async def register(body: EmailBody):
    """
    Create a patient account (idempotent) and issue a magic verification link.

    In development, the magic link is returned in the response body AND logged
    to the console — no SMTP needed.
    """
    await _get_or_create_patient(body.email)
    link = await _create_magic_link(body.email)
    return MagicLinkResponse(
        message="Magic link sent (dev: returned in this response)",
        magic_link=link,
    )


@router.post("/login", response_model=MagicLinkResponse)
async def login(body: EmailBody):
    """
    Request a magic login link.

    Auto-creates the account if it doesn't exist (low-friction onboarding).
    """
    await _get_or_create_patient(body.email)
    link = await _create_magic_link(body.email)
    return MagicLinkResponse(
        message="Magic link sent (dev: returned in this response)",
        magic_link=link,
    )


@router.get("/verify", response_model=PatientInfo)
async def verify(token: str, response: Response):
    """
    Exchange a magic token for a persistent session cookie.

    Flow:
      1. Look up token in Redis → get email
      2. Delete token (single-use)
      3. Mark patient as verified
      4. Create session token → store in Redis
      5. Set patient_session cookie
      6. Return patient info
    """
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.patient import Patient

    redis = await get_redis()
    try:
        email = await redis.get(f"magic_token:{token}")
        if not email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired magic link. Please request a new one.",
            )

        # Delete the token (single-use)
        await redis.delete(f"magic_token:{token}")

        # Mark patient verified
        async with AsyncSessionLocal() as session:
            result = await session.execute(
                select(Patient).where(Patient.email == email)
            )
            patient = result.scalar_one_or_none()
            if not patient:
                raise HTTPException(status_code=404, detail="Patient not found.")

            patient.is_verified = True
            await session.commit()
            patient_id = str(patient.id)

        # Create persistent session
        session_token = secrets.token_urlsafe(32)
        await redis.setex(f"session:{session_token}", SESSION_TTL, patient_id)

        # Set HttpOnly cookie
        response.set_cookie(
            key="patient_session",
            value=session_token,
            max_age=SESSION_TTL,
            httponly=True,
            samesite="lax",
            secure=False,  # set True in production (HTTPS)
        )

        logger.info("Patient verified and session created: %s (id=%s)", email, patient_id)
        return PatientInfo(patient_id=patient_id, email=email, is_verified=True)

    finally:
        await redis.aclose()


@router.get("/me", response_model=PatientInfo)
async def me(patient_session: Optional[str] = Cookie(default=None)):
    """Return info about the currently authenticated patient."""
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.patient import Patient

    if not patient_session:
        raise HTTPException(status_code=401, detail="Not authenticated.")

    redis = await get_redis()
    try:
        patient_id_str = await redis.get(f"session:{patient_session}")
        if not patient_id_str:
            raise HTTPException(status_code=401, detail="Session expired. Please log in again.")

        async with AsyncSessionLocal() as session:
            result = await session.execute(
                select(Patient).where(Patient.id == uuid.UUID(patient_id_str))
            )
            patient = result.scalar_one_or_none()
            if not patient:
                raise HTTPException(status_code=404, detail="Patient not found.")

        return PatientInfo(
            patient_id=str(patient.id),
            email=patient.email,
            is_verified=patient.is_verified,
        )
    finally:
        await redis.aclose()


@router.post("/logout")
async def logout(response: Response, patient_session: Optional[str] = Cookie(default=None)):
    """Invalidate the current session."""
    if patient_session:
        redis = await get_redis()
        try:
            await redis.delete(f"session:{patient_session}")
        finally:
            await redis.aclose()

    response.delete_cookie("patient_session")
    return {"message": "Logged out."}
