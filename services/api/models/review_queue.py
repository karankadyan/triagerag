"""
ReviewQueue ORM Model
Maps to the `review_queue` table.
Low-confidence or out-of-scope queries are flagged here for the doctor to answer manually.
The OutputValidator node (Week 8) writes to this table.
"""
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import Float, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from database import Base


class ReviewStatus:
    PENDING = "pending"
    ANSWERED = "answered"
    DISMISSED = "dismissed"


class ReviewQueue(Base):
    __tablename__ = "review_queue"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    doctor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("doctors.id"),
        nullable=False,
        index=True,
    )
    audit_log_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("audit_logs.id"),
        nullable=True,
    )

    original_query: Mapped[str] = mapped_column(Text, nullable=False)
    # What the agent said before giving up / being flagged (may be None)
    agent_answer: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confidence_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # Doctor writes this via the review-queue UI (Week 11)
    curated_answer: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(
        String(20), default=ReviewStatus.PENDING, index=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)

    # ── Relationships ─────────────────────────────────────────────────────────
    doctor: Mapped["Doctor"] = relationship("Doctor", back_populates="review_queue")
    audit_log: Mapped[Optional["AuditLog"]] = relationship(
        "AuditLog", back_populates="review_queue_item"
    )

    def __repr__(self) -> str:
        return f"<ReviewQueue id={self.id} status={self.status}>"
