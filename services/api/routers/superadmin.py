"""
Super-Admin Router — Week 13
==============================
Platform-wide management endpoints. Requires a JWT with is_superadmin=true.

Endpoints:
  GET  /api/v1/admin/doctors           — list all doctor accounts
  POST /api/v1/admin/doctors           — create a new doctor account
  GET  /api/v1/admin/doctors/{id}      — get a single doctor's details
  PUT  /api/v1/admin/doctors/{id}/suspend   — suspend a doctor
  PUT  /api/v1/admin/doctors/{id}/reinstate — reinstate a suspended doctor
  GET  /api/v1/admin/stats             — platform-wide usage stats

All DB operations use get_db_superadmin() which sets app.is_superadmin=true,
bypassing the tenant RLS policies so cross-doctor data is accessible.
"""
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select

from middleware.tenant_guard import require_superadmin

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/admin", tags=["Super Admin"])


# ── Schemas ───────────────────────────────────────────────────────────────────

class DoctorSummary(BaseModel):
    id: str
    email: str
    name: str
    slug: str
    is_active: bool
    is_suspended: bool
    portal_mode: str
    created_at: str


class DoctorListResponse(BaseModel):
    doctors: list[DoctorSummary]
    total: int


class CreateDoctorBody(BaseModel):
    email: EmailStr
    name: str
    slug: str
    password: str
    portal_mode: str = "standalone"


class PlatformStats(BaseModel):
    total_doctors: int
    active_doctors: int
    suspended_doctors: int
    total_documents: int
    total_chunks: int
    total_audit_logs: int
    total_review_items: int


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/doctors", response_model=DoctorListResponse)
async def list_doctors(
    _: uuid.UUID = Depends(require_superadmin),
    limit: int = 50,
    offset: int = 0,
):
    """List all doctor accounts on the platform."""
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import get_db_superadmin
    from models.doctor import Doctor

    async with get_db_superadmin() as session:
        count_result = await session.execute(select(func.count(Doctor.id)))
        total = count_result.scalar_one()

        result = await session.execute(
            select(Doctor).order_by(Doctor.created_at.desc()).limit(limit).offset(offset)
        )
        doctors = result.scalars().all()

    return DoctorListResponse(
        total=total,
        doctors=[
            DoctorSummary(
                id=str(d.id),
                email=d.email,
                name=d.name,
                slug=d.slug,
                is_active=d.is_active,
                is_suspended=getattr(d, "is_suspended", False),
                portal_mode=d.portal_mode,
                created_at=d.created_at.isoformat(),
            )
            for d in doctors
        ],
    )


@router.post("/doctors", response_model=DoctorSummary, status_code=201)
async def create_doctor(
    body: CreateDoctorBody,
    _: uuid.UUID = Depends(require_superadmin),
):
    """Create a new doctor account with a bcrypt-hashed password."""
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import get_db_superadmin
    from models.doctor import Doctor
    from utils.jwt_utils import hash_password

    async with get_db_superadmin() as session:
        # Check for duplicate email / slug
        existing = await session.execute(
            select(Doctor).where(
                (Doctor.email == body.email) | (Doctor.slug == body.slug)
            )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A doctor with this email or slug already exists.",
            )

        doctor = Doctor(
            email=body.email,
            name=body.name,
            slug=body.slug,
            password_hash=hash_password(body.password),
            portal_mode=body.portal_mode,
        )
        session.add(doctor)
        await session.flush()
        await session.refresh(doctor)

    logger.info("Super-admin created doctor: %s (%s)", body.email, doctor.id)

    return DoctorSummary(
        id=str(doctor.id),
        email=doctor.email,
        name=doctor.name,
        slug=doctor.slug,
        is_active=doctor.is_active,
        is_suspended=False,
        portal_mode=doctor.portal_mode,
        created_at=doctor.created_at.isoformat(),
    )


@router.get("/doctors/{doctor_id}", response_model=DoctorSummary)
async def get_doctor(
    doctor_id: uuid.UUID,
    _: uuid.UUID = Depends(require_superadmin),
):
    """Get details of a single doctor account."""
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import get_db_superadmin
    from models.doctor import Doctor

    async with get_db_superadmin() as session:
        result = await session.execute(select(Doctor).where(Doctor.id == doctor_id))
        doctor = result.scalar_one_or_none()

    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found.")

    return DoctorSummary(
        id=str(doctor.id),
        email=doctor.email,
        name=doctor.name,
        slug=doctor.slug,
        is_active=doctor.is_active,
        is_suspended=getattr(doctor, "is_suspended", False),
        portal_mode=doctor.portal_mode,
        created_at=doctor.created_at.isoformat(),
    )


@router.put("/doctors/{doctor_id}/suspend", status_code=200)
async def suspend_doctor(
    doctor_id: uuid.UUID,
    _: uuid.UUID = Depends(require_superadmin),
):
    """Suspend a doctor account. Prevents login and new chat sessions."""
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import get_db_superadmin
    from models.doctor import Doctor

    async with get_db_superadmin() as session:
        result = await session.execute(select(Doctor).where(Doctor.id == doctor_id))
        doctor = result.scalar_one_or_none()

        if not doctor:
            raise HTTPException(status_code=404, detail="Doctor not found.")

        doctor.is_suspended = True
        doctor.is_active = False
        await session.commit()

    # Revoke refresh token from Redis
    import redis.asyncio as aioredis
    from config import get_settings
    redis = await aioredis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        await redis.delete(f"doctor:refresh:{doctor_id}")
    finally:
        await redis.aclose()

    logger.info("Doctor suspended: %s", doctor_id)
    return {"message": f"Doctor {doctor_id} suspended successfully."}


@router.put("/doctors/{doctor_id}/reinstate", status_code=200)
async def reinstate_doctor(
    doctor_id: uuid.UUID,
    _: uuid.UUID = Depends(require_superadmin),
):
    """Reinstate a previously suspended doctor account."""
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import get_db_superadmin
    from models.doctor import Doctor

    async with get_db_superadmin() as session:
        result = await session.execute(select(Doctor).where(Doctor.id == doctor_id))
        doctor = result.scalar_one_or_none()

        if not doctor:
            raise HTTPException(status_code=404, detail="Doctor not found.")

        doctor.is_suspended = False
        doctor.is_active = True
        await session.commit()

    logger.info("Doctor reinstated: %s", doctor_id)
    return {"message": f"Doctor {doctor_id} reinstated successfully."}


@router.get("/stats", response_model=PlatformStats)
async def platform_stats(_: uuid.UUID = Depends(require_superadmin)):
    """Platform-wide usage statistics (no patient data exposed)."""
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import get_db_superadmin
    from models.doctor import Doctor
    from models.document import Document
    from models.chunk import Chunk
    from models.audit_log import AuditLog
    from models.review_queue import ReviewQueue

    async with get_db_superadmin() as session:
        total_doctors = (await session.execute(select(func.count(Doctor.id)))).scalar_one()
        active_doctors = (await session.execute(
            select(func.count(Doctor.id)).where(Doctor.is_active == True)
        )).scalar_one()
        # is_suspended may not exist yet in old rows — use is_active=False as proxy
        suspended_doctors = total_doctors - active_doctors
        total_documents = (await session.execute(select(func.count(Document.id)))).scalar_one()
        total_chunks = (await session.execute(select(func.count(Chunk.id)))).scalar_one()
        total_audit_logs = (await session.execute(select(func.count(AuditLog.id)))).scalar_one()
        total_review_items = (await session.execute(select(func.count(ReviewQueue.id)))).scalar_one()

    return PlatformStats(
        total_doctors=total_doctors,
        active_doctors=active_doctors,
        suspended_doctors=suspended_doctors,
        total_documents=total_documents,
        total_chunks=total_chunks,
        total_audit_logs=total_audit_logs,
        total_review_items=total_review_items,
    )
