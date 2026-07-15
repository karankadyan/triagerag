"""
Doctor ORM Model
Maps to the `doctors` table. Each doctor owns one knowledge base.
All patient queries are scoped to a specific doctor via doctor_id.
"""
import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, Float, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from database import Base


class Doctor(Base):
    __tablename__ = "doctors"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)

    # ── Portal config ─────────────────────────────────────────────────────────
    portal_mode: Mapped[str] = mapped_column(String(20), default="standalone")
    disclaimer: Mapped[str] = mapped_column(
        Text,
        default="This AI is for informational purposes only and does not replace professional medical advice.",
    )
    confidence_threshold: Mapped[float] = mapped_column(Float, default=0.65)

    # ── Model config (local Ollama by default; swappable to openai/gemini) ───
    llm_model: Mapped[str] = mapped_column(String(100), default="llama3.2:3b")
    embedding_model: Mapped[str] = mapped_column(
        String(100), default="nomic-embed-text"
    )
    max_retries: Mapped[int] = mapped_column(Integer, default=3)

    # ── Status & feature flags ────────────────────────────────────────────────
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_suspended: Mapped[bool] = mapped_column(Boolean, default=False)   # Week 13
    is_superadmin: Mapped[bool] = mapped_column(Boolean, default=False)  # Week 13
    features: Mapped[dict] = mapped_column(JSON, default=dict)
    # Week 15: incremented on KB mutation — invalidates semantic cache namespace
    cache_version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default='0',
        comment='Incremented on upload/delete/review to bust semantic cache'
    )

    # ── Timestamps ────────────────────────────────────────────────────────────
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    # ── Relationships ─────────────────────────────────────────────────────────
    documents: Mapped[list["Document"]] = relationship(
        "Document", back_populates="doctor", cascade="all, delete-orphan"
    )
    chunks: Mapped[list["Chunk"]] = relationship(
        "Chunk", back_populates="doctor", cascade="all, delete-orphan"
    )
    audit_logs: Mapped[list["AuditLog"]] = relationship(
        "AuditLog", back_populates="doctor"
    )
    review_queue: Mapped[list["ReviewQueue"]] = relationship(
        "ReviewQueue", back_populates="doctor"
    )

    def __repr__(self) -> str:
        return f"<Doctor id={self.id} slug={self.slug}>"
