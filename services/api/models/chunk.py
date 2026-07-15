"""
Chunk ORM Model — The vector store.
Maps to the `chunks` table.

CRITICAL INVARIANT:
  Every query against this table MUST include WHERE doctor_id = :doctor_id.
  This is the primary tenant isolation layer for the vector search.

Embedding dimension:
  - 768  for nomic-embed-text (Ollama local — current dev config)
  - 1536 for text-embedding-3-small (OpenAI — production)
  Config: settings.ollama_embed_dimension
"""
import uuid
from datetime import datetime
from typing import Optional

from pgvector.sqlalchemy import Vector
from sqlalchemy import ForeignKey, Integer, JSON, String, Text
from sqlalchemy.dialects.postgresql import TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from database import Base
from config import get_settings

settings = get_settings()


class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    # ── Tenant isolation — NEVER query without this filter ───────────────────
    doctor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("doctors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,  # idx_chunks_doctor_id — all vector queries filter by this
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # ── Text content ──────────────────────────────────────────────────────────
    # content  = raw chunk text (shown to patient as citation source)
    # context  = LLM-prepended summary (used for embedding — richer signal)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    context: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Vector embedding ──────────────────────────────────────────────────────
    # Dimension is set from config so changing the embedding model
    # only requires changing the env var + re-running a migration.
    embedding: Mapped[Optional[list[float]]] = mapped_column(
        Vector(settings.ollama_embed_dimension), nullable=True
    )

    # ── Position metadata ─────────────────────────────────────────────────────
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    page_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    section_title: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # Named `metadata` in DB; `extra_metadata` in Python to avoid SQLAlchemy collision
    extra_metadata: Mapped[dict] = mapped_column("metadata", JSON, default=dict)

    # Week 15: Persistent FTS — GENERATED ALWAYS in Postgres, read-only in Python
    # Never write this field; Postgres updates it automatically on INSERT/UPDATE.
    ts_content: Mapped[Optional[object]] = mapped_column(
        TSVECTOR,
        nullable=True,
        comment='Generated tsvector of content — maintained by Postgres'
    )

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    # ── Relationships ─────────────────────────────────────────────────────────
    doctor: Mapped["Doctor"] = relationship("Doctor", back_populates="chunks")
    document: Mapped["Document"] = relationship("Document", back_populates="chunks")

    def __repr__(self) -> str:
        return (
            f"<Chunk id={self.id} doc={self.document_id} "
            f"idx={self.chunk_index} page={self.page_number}>"
        )
