"""
Settings Router — Week 10 Admin API.

Allows doctors to read and update their configuration:
  - confidence_threshold: when to flag answers to review_queue
  - disclaimer: medical disclaimer appended to all answers
  - max_retries: how many query rewrites before giving up
  - llm_model: which Ollama model to use (swappable)
  - portal_mode: standalone | embedded

Why this matters:
  These settings directly affect patient-facing behaviour:
    • confidence_threshold too low → patients get unvetted low-confidence answers
    • disclaimer wrong → legal exposure
    • max_retries 0 → no self-correction on failed retrievals

  Before Week 10, all values were hardcoded constants in the API layer.
  From Week 10 onwards, the doctor controls them via PUT /settings.

Endpoints:
  GET  /api/v1/settings        — Read current doctor settings
  PUT  /api/v1/settings        — Update one or more settings
"""
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/settings", tags=["Settings"])

DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"


# ── Schemas ───────────────────────────────────────────────────────────────────

class SettingsResponse(BaseModel):
    doctor_id: str
    confidence_threshold: float
    disclaimer: str
    max_retries: int
    llm_model: str
    embedding_model: str
    portal_mode: str
    is_active: bool
    updated_at: str


class SettingsUpdateRequest(BaseModel):
    confidence_threshold: Optional[float] = Field(
        None, ge=0.0, le=1.0,
        description="Confidence threshold below which answers are flagged for review (0.0–1.0)"
    )
    disclaimer: Optional[str] = Field(
        None, max_length=2000,
        description="Medical disclaimer appended to every generated answer"
    )
    max_retries: Optional[int] = Field(
        None, ge=0, le=5,
        description="Max query rewrites before giving up (0–5)"
    )
    llm_model: Optional[str] = Field(
        None, max_length=100,
        description="Ollama model name (e.g. llama3.2:3b, llama3.1:8b)"
    )
    portal_mode: Optional[str] = Field(
        None,
        description="standalone | embedded"
    )

    @field_validator("portal_mode")
    @classmethod
    def validate_portal_mode(cls, v):
        if v is not None and v not in ("standalone", "embedded"):
            raise ValueError("portal_mode must be 'standalone' or 'embedded'")
        return v

    @field_validator("llm_model")
    @classmethod
    def validate_llm_model(cls, v):
        if v is not None and not v.strip():
            raise ValueError("llm_model cannot be empty")
        return v


class SettingsUpdateResponse(BaseModel):
    updated: bool
    fields_changed: list[str]
    settings: SettingsResponse


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("", response_model=SettingsResponse)
async def get_settings():
    """
    Read the current doctor's configuration settings.

    These settings control:
    - `confidence_threshold`: below this score, answers go to review queue
    - `disclaimer`: appended to every AI-generated answer (medical-legal)
    - `max_retries`: max query rewrites before the agent gives up
    - `llm_model`: which local Ollama model to use
    - `portal_mode`: standalone (direct) or embedded (widget mode)
    """
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.doctor import Doctor
    from sqlalchemy import select

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Doctor).where(Doctor.id == uuid.UUID(DEV_DOCTOR_ID))
        )
        doctor = result.scalar_one_or_none()

    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found")

    return SettingsResponse(
        doctor_id=str(doctor.id),
        confidence_threshold=doctor.confidence_threshold,
        disclaimer=doctor.disclaimer,
        max_retries=doctor.max_retries,
        llm_model=doctor.llm_model,
        embedding_model=doctor.embedding_model,
        portal_mode=doctor.portal_mode,
        is_active=doctor.is_active,
        updated_at=doctor.updated_at.isoformat(),
    )


@router.put("", response_model=SettingsUpdateResponse)
async def update_settings(body: SettingsUpdateRequest):
    """
    Update one or more doctor configuration settings.

    Only the fields you provide will be updated — all others remain unchanged.
    Changes take effect immediately on the next patient query.

    **Impact of each setting:**
    - `confidence_threshold`: raise it to flag more answers for review; lower it to trust the AI more
    - `max_retries`: 0 disables query rewriting; 3 is the recommended balance
    - `llm_model`: change to llama3.1:8b for better quality (slower) or llama3.2:1b for speed
    """
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.doctor import Doctor
    from sqlalchemy import select

    # Nothing to update
    update_data = body.model_dump(exclude_none=True)
    if not update_data:
        raise HTTPException(
            status_code=422,
            detail="No fields provided for update. Include at least one setting to change."
        )

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Doctor).where(Doctor.id == uuid.UUID(DEV_DOCTOR_ID))
        )
        doctor = result.scalar_one_or_none()

        if not doctor:
            raise HTTPException(status_code=404, detail="Doctor not found")

        fields_changed = []
        for field, value in update_data.items():
            if getattr(doctor, field) != value:
                setattr(doctor, field, value)
                fields_changed.append(field)

        if fields_changed:
            session.add(doctor)
            await session.commit()
            await session.refresh(doctor)

        logger.info(
            "Settings updated: doctor_id=%s fields=%s",
            DEV_DOCTOR_ID, fields_changed,
        )

    return SettingsUpdateResponse(
        updated=bool(fields_changed),
        fields_changed=fields_changed,
        settings=SettingsResponse(
            doctor_id=str(doctor.id),
            confidence_threshold=doctor.confidence_threshold,
            disclaimer=doctor.disclaimer,
            max_retries=doctor.max_retries,
            llm_model=doctor.llm_model,
            embedding_model=doctor.embedding_model,
            portal_mode=doctor.portal_mode,
            is_active=doctor.is_active,
            updated_at=doctor.updated_at.isoformat(),
        ),
    )
