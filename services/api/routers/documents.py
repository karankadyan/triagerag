"""
Documents Router — Week 5 document management API.

Endpoints:
  POST   /api/v1/documents/upload         — Upload file, queue Celery task
  GET    /api/v1/documents                — List all documents for current doctor
  GET    /api/v1/documents/{id}/status    — Poll processing status
  DELETE /api/v1/documents/{id}           — Delete document + all its chunks

Week 15: Replaced BM25 cache invalidation with cache_version increment.
  Postgres FTS (GIN index) needs no explicit invalidation — it's always current.
  But the semantic (answer) cache must be busted when the KB changes.
  cache_version is included in the Redis key so old entries are orphaned automatically.
"""
import logging
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select, delete, text

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/documents", tags=["Documents"])

DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"


# ── Cache version helper ───────────────────────────────────────────────────────

async def _bump_cache_version(doctor_id: str, db_session_factory) -> None:
    """
    Atomically increment doctors.cache_version for the given doctor.

    Called after any knowledge base mutation (upload, delete, review correction).
    The semantic cache key includes cache_version, so old entries become orphaned
    and expire naturally via Redis TTL — no SCAN+DELETE needed.
    """
    try:
        async with db_session_factory() as session:
            await session.execute(
                text("""
                    UPDATE doctors
                    SET cache_version = cache_version + 1
                    WHERE id = :doctor_id::uuid
                """),
                {"doctor_id": doctor_id},
            )
            await session.commit()
        logger.info("cache_version bumped for doctor=%s", doctor_id)
    except Exception as exc:
        logger.warning("Failed to bump cache_version for doctor=%s: %s", doctor_id, exc)
        # Non-critical — worst case: semantic cache serves stale answer until TTL



# ── Schemas ───────────────────────────────────────────────────────────────────

class UploadResponse(BaseModel):
    document_id: str
    filename: str
    status: str
    message: str
    task_id: Optional[str] = None


class DocumentStatusResponse(BaseModel):
    document_id: str
    filename: str
    status: str
    chunk_count: int
    doc_type: Optional[str]
    specialty: Optional[str]
    trust_level: str
    file_type: str
    created_at: str


class DocumentListResponse(BaseModel):
    documents: list[DocumentStatusResponse]
    total: int


class DeleteResponse(BaseModel):
    document_id: str
    deleted: bool
    chunks_removed: int


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/upload", response_model=UploadResponse, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    file: UploadFile = File(..., description="PDF, DOCX, or TXT document"),
    doc_type: Optional[str] = Form(None),
    specialty: Optional[str] = Form(None),
    publication_year: Optional[int] = Form(None),
    trust_level: str = Form("standard"),
    enable_context_tagging: bool = Form(False),  # Default OFF for speed in dev
):
    """
    Upload a medical document for async background processing.

    Returns 202 Accepted immediately with a document_id.
    Poll GET /documents/{id}/status to track progress.

    **Context tagging** calls the LLM for each chunk (~4s/chunk).
    Leave it OFF during development unless you want to wait.
    """
    import os
    import sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from config import get_settings
    from database import AsyncSessionLocal
    from models.document import Document, DocumentStatus

    settings = get_settings()

    # Validate file type
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in [".pdf", ".docx", ".doc", ".txt", ".md"]:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported file type '{suffix}'. Use PDF, DOCX, or TXT."
        )

    # Save file
    storage_path = Path(settings.local_storage_path)
    storage_path.mkdir(parents=True, exist_ok=True)

    doc_id = str(uuid.uuid4())
    safe_filename = f"{doc_id}_{file.filename}"
    dest_path = storage_path / safe_filename

    content = await file.read()
    dest_path.write_bytes(content)

    doctor_id = DEV_DOCTOR_ID

    # Create Document record with status=pending
    async with AsyncSessionLocal() as session:
        doc = Document(
            id=uuid.UUID(doc_id),
            doctor_id=uuid.UUID(doctor_id),
            filename=file.filename,
            file_path=str(dest_path),
            file_type=suffix.lstrip("."),
            doc_type=doc_type,
            specialty=specialty,
            publication_year=publication_year,
            trust_level=trust_level,
            status=DocumentStatus.PENDING,
        )
        session.add(doc)
        await session.commit()

    # Queue the Celery task
    task_id = None
    try:
        from tasks.document_processing import process_document_task
        task = process_document_task.delay(
            document_id=doc_id,
            doctor_id=doctor_id,
            file_path=str(dest_path),
            doc_type=doc_type,
            specialty=specialty,
            publication_year=publication_year,
            trust_level=trust_level,
            enable_context_tagging=enable_context_tagging,
        )
        task_id = task.id
        logger.info("Queued Celery task %s for doc %s", task_id, doc_id)
    except Exception as e:
        # Celery not running? Fall back to sync pipeline in-process
        logger.warning(
            "Celery unavailable (%s) — running pipeline synchronously", e
        )
        from ingestion.pipeline import IngestionPipeline, PipelineConfig
        pipeline = IngestionPipeline.from_settings(
            settings, db_session_factory=AsyncSessionLocal
        )
        config = PipelineConfig(
            doctor_id=doctor_id,
            file_path=str(dest_path),
            doc_type=doc_type,
            specialty=specialty,
            publication_year=publication_year,
            trust_level=trust_level,
            enable_context_tagging=enable_context_tagging,
            document_id=doc_id,
        )
        await pipeline.run(config)

    # Week 15: Bump cache_version to invalidate semantic cache for this doctor
    # Postgres FTS (GIN index) doesn't need explicit invalidation — it's always current.
    await _bump_cache_version(doctor_id, AsyncSessionLocal)


    return UploadResponse(
        document_id=doc_id,
        filename=file.filename,
        status="pending",
        task_id=task_id,
        message=(
            "Document queued for processing. "
            f"Poll GET /api/v1/documents/{doc_id}/status to track progress."
        ),
    )


@router.get("", response_model=DocumentListResponse)
async def list_documents():
    """List all indexed documents for the current doctor."""
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.document import Document

    doctor_id = uuid.UUID(DEV_DOCTOR_ID)

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Document)
            .where(Document.doctor_id == doctor_id)
            .order_by(Document.created_at.desc())
        )
        docs = result.scalars().all()

    return DocumentListResponse(
        documents=[
            DocumentStatusResponse(
                document_id=str(d.id),
                filename=d.filename,
                status=d.status,
                chunk_count=d.chunk_count,
                doc_type=d.doc_type,
                specialty=d.specialty,
                trust_level=d.trust_level,
                file_type=d.file_type,
                created_at=d.created_at.isoformat(),
            )
            for d in docs
        ],
        total=len(docs),
    )


@router.get("/{document_id}/status", response_model=DocumentStatusResponse)
async def get_document_status(document_id: str):
    """Poll the processing status of a document."""
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.document import Document

    try:
        doc_uuid = uuid.UUID(document_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid document_id")

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Document).where(
                Document.id == doc_uuid,
                Document.doctor_id == uuid.UUID(DEV_DOCTOR_ID),
            )
        )
        doc = result.scalar_one_or_none()

    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    return DocumentStatusResponse(
        document_id=str(doc.id),
        filename=doc.filename,
        status=doc.status,
        chunk_count=doc.chunk_count,
        doc_type=doc.doc_type,
        specialty=doc.specialty,
        trust_level=doc.trust_level,
        file_type=doc.file_type,
        created_at=doc.created_at.isoformat(),
    )


@router.delete("/{document_id}", response_model=DeleteResponse)
async def delete_document(document_id: str):
    """
    Delete a document and all its associated chunks from the vector store.
    This is a hard delete — the file on disk is also removed.
    """
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.document import Document, DocumentStatus
    from models.chunk import Chunk

    try:
        doc_uuid = uuid.UUID(document_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid document_id")

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Document).where(
                Document.id == doc_uuid,
                Document.doctor_id == uuid.UUID(DEV_DOCTOR_ID),
            )
        )
        doc = result.scalar_one_or_none()

        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")

        # Week 10 (Issue 10): Guard against deleting while Celery is processing.
        # A race between DELETE and an in-flight Celery task can leave orphaned
        # chunks in the vector store (task writes after the document row is gone).
        if doc.status == DocumentStatus.PROCESSING:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Cannot delete '{doc.filename}' while it is being processed. "
                    "Wait for status to become 'indexed' or 'failed', then retry."
                ),
            )

        # Count chunks before deletion
        from sqlalchemy import func, select as sa_select
        count_result = await session.execute(
            sa_select(func.count(Chunk.id)).where(Chunk.document_id == doc_uuid)
        )
        chunk_count = count_result.scalar()

        # Cascade delete handles chunks via FK — just delete the document
        await session.delete(doc)
        await session.commit()

    # Remove file from disk
    try:
        if Path(doc.file_path).exists():
            Path(doc.file_path).unlink()
    except Exception as e:
        logger.warning("Could not remove file %s: %s", doc.file_path, e)

    # Week 15: Bump cache_version to invalidate semantic cache for this doctor
    # Postgres FTS GIN index is always current — no BM25 re-invalidation needed.
    await _bump_cache_version(str(DEV_DOCTOR_ID), AsyncSessionLocal)

    return DeleteResponse(
        document_id=document_id,
        deleted=True,
        chunks_removed=chunk_count or 0,
    )
