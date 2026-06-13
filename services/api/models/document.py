"""
Document ORM Model
Maps to the `documents` table.
Each document belongs to exactly one doctor (enforced by doctor_id FK + CASCADE).
Processing status is tracked here so the frontend can poll for completion.
"""
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from database import Base

# ── Enum-like string constants (stored as VARCHAR, not PG ENUM for flexibility)
class DocumentStatus:
    PENDING = "pending"
    PROCESSING = "processing"
    INDEXED = "indexed"
    FAILED = "failed"


class DocumentType:
    TEXTBOOK = "textbook"
    RESEARCH = "research"
    GUIDELINE = "guideline"
    NOTES = "notes"


class TrustLevel:
    PRIMARY = "primary"
    STANDARD = "standard"
    SUPPLEMENTARY = "supplementary"


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # CRITICAL: every document is scoped to exactly one doctor
    doctor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("doctors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    # Path within LOCAL_STORAGE_PATH (or S3 key in production)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_type: Mapped[str] = mapped_column(String(20), nullable=False)  # pdf | docx | txt

    # Metadata set by doctor at upload time
    doc_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    specialty: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    publication_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    trust_level: Mapped[str] = mapped_column(String(20), default=TrustLevel.STANDARD)

    # Processing pipeline state
    status: Mapped[str] = mapped_column(String(20), default=DocumentStatus.PENDING)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    # ── Relationships ─────────────────────────────────────────────────────────
    doctor: Mapped["Doctor"] = relationship("Doctor", back_populates="documents")
    chunks: Mapped[list["Chunk"]] = relationship(
        "Chunk", back_populates="document", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Document id={self.id} filename={self.filename} status={self.status}>"
