"""
JWT Utilities — Week 13
========================
Signs and verifies JWT tokens for doctor authentication.

Token types:
  - access_token  : short-lived (60 min), carries doctor_id + is_superadmin
  - refresh_token : long-lived (30 days), used to get new access tokens

Usage:
    from utils.jwt_utils import create_doctor_tokens, decode_doctor_token
"""
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from jose import JWTError, jwt
from passlib.context import CryptContext

# ── Password hashing ──────────────────────────────────────────────────────────
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


# ── JWT config ────────────────────────────────────────────────────────────────
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60
REFRESH_TOKEN_EXPIRE_DAYS = 30


def _get_secret() -> str:
    from config import get_settings
    return get_settings().jwt_secret


# ── Token creation ────────────────────────────────────────────────────────────

def create_access_token(
    doctor_id: uuid.UUID,
    is_superadmin: bool = False,
) -> str:
    """Create a short-lived doctor access token."""
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": str(doctor_id),
        "type": "access",
        "is_superadmin": is_superadmin,
        "exp": expire,
    }
    return jwt.encode(payload, _get_secret(), algorithm=ALGORITHM)


def create_refresh_token(doctor_id: uuid.UUID) -> str:
    """Create a long-lived refresh token (stored hash in Redis)."""
    expire = datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    payload = {
        "sub": str(doctor_id),
        "type": "refresh",
        "exp": expire,
    }
    return jwt.encode(payload, _get_secret(), algorithm=ALGORITHM)


def create_doctor_tokens(doctor_id: uuid.UUID, is_superadmin: bool = False) -> dict:
    """Return both access and refresh tokens."""
    return {
        "access_token": create_access_token(doctor_id, is_superadmin=is_superadmin),
        "refresh_token": create_refresh_token(doctor_id),
        "token_type": "bearer",
        "expires_in": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    }


# ── Token verification ────────────────────────────────────────────────────────

class TokenPayload:
    def __init__(self, doctor_id: uuid.UUID, is_superadmin: bool):
        self.doctor_id = doctor_id
        self.is_superadmin = is_superadmin


def decode_doctor_token(token: str, expected_type: str = "access") -> Optional[TokenPayload]:
    """
    Decode and validate a doctor JWT.

    Returns TokenPayload on success, None if invalid/expired.
    """
    try:
        payload = jwt.decode(token, _get_secret(), algorithms=[ALGORITHM])
        if payload.get("type") != expected_type:
            return None
        doctor_id = uuid.UUID(payload["sub"])
        is_superadmin = payload.get("is_superadmin", False)
        return TokenPayload(doctor_id=doctor_id, is_superadmin=is_superadmin)
    except (JWTError, KeyError, ValueError):
        return None
