"""
AuditLog ORM Model
Maps to the `audit_logs` table.
Every patient query — successful, flagged, or emergency — is written here.
PII is masked BEFORE this write (in InputSanitizer node, Week 9).
"""
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import ARRAY, Boolean, Float, ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from database import Base


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    # ── Tenant & session context ───────────────────────────────────────────────
    doctor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("doctors.id"),
        nullable=False,
        index=True,
    )
    # NULL for anonymous sessions
    patient_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("patients.id"),
        nullable=True,
    )
    # Anonymous session identifier (nanoid from frontend)
    session_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Query data (PII already masked before writing) ─────────────────────────
    raw_query: Mapped[str] = mapped_column(Text, nullable=False)
    rewritten_query: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Retrieval & generation results ─────────────────────────────────────────
    retrieved_chunk_ids: Mapped[Optional[list[uuid.UUID]]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=True
    )
    answer: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confidence_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # ── Flags ─────────────────────────────────────────────────────────────────
    was_flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    emergency_triggered: Mapped[bool] = mapped_column(Boolean, default=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)

    # ── Performance ───────────────────────────────────────────────────────────
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    token_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Week 14: SSE trace correlation ID
    trace_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True,
        comment='Links SSE stream, structlog lines, and Celery tasks for this turn'
    )


    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)

    # ── Relationships ─────────────────────────────────────────────────────────
    doctor: Mapped["Doctor"] = relationship("Doctor", back_populates="audit_logs")
    patient: Mapped[Optional["Patient"]] = relationship(
        "Patient", back_populates="audit_logs"
    )
    review_queue_item: Mapped[Optional["ReviewQueue"]] = relationship(
        "ReviewQueue", back_populates="audit_log", uselist=False
    )

    def __repr__(self) -> str:
        return f"<AuditLog id={self.id} flagged={self.was_flagged} emergency={self.emergency_triggered}>"
