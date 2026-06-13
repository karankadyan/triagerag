"""
Document Processing Celery Tasks.

Tasks defined here:
  process_document_task  — Full ingest pipeline (load→chunk→tag→embed→store)
  reindex_document_task  — Re-run pipeline on an existing document (keeps same doc_id)

These tasks run in the 'ingestion' queue, separate from the API process.
The API submits the task and immediately returns a document_id to the caller.
The caller polls GET /documents/{id}/status to track progress.

How it works:
  1. FastAPI uploads file, creates Document(status=pending), returns doc_id
  2. FastAPI calls process_document_task.delay(doc_id, config_dict)
  3. Celery worker picks it up, runs IngestionPipeline, updates Document status
  4. Frontend polls /documents/{id}/status until status == "indexed"
"""
import asyncio
import logging
import os
import sys
from typing import Any

logger = logging.getLogger(__name__)

# Ensure API package is importable inside the Celery worker process
_api_dir = os.path.dirname(os.path.dirname(__file__))
_services_dir = os.path.dirname(_api_dir)
for _p in [_api_dir, _services_dir]:
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _run_async(coro):
    """
    Run an async coroutine from a sync Celery task.
    Creates a fresh event loop each time (safe for Celery worker processes).
    """
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _get_pipeline():
    """Build an IngestionPipeline wired to the DB session factory."""
    from config import get_settings
    from database import AsyncSessionLocal
    from ingestion.pipeline import IngestionPipeline

    settings = get_settings()
    return IngestionPipeline.from_settings(settings, db_session_factory=AsyncSessionLocal)


def _get_celery():
    from celery_app import celery_app
    return celery_app


# ── Tasks ─────────────────────────────────────────────────────────────────────

def process_document_task(
    document_id: str,
    doctor_id: str,
    file_path: str,
    doc_type: str | None = None,
    specialty: str | None = None,
    publication_year: int | None = None,
    trust_level: str = "standard",
    enable_context_tagging: bool = True,
) -> dict[str, Any]:
    """
    Main ingestion task — runs the full pipeline for one document.

    This is registered as a Celery task via @celery_app.task in celery_app.py.
    Called via process_document_task.delay(...) from the upload endpoint.

    Returns a dict with the PipelineResult fields for the Celery result backend.
    """
    logger.info(
        "Celery task started: doc_id=%s file=%s doctor=%s",
        document_id, file_path, doctor_id
    )

    from ingestion.pipeline import PipelineConfig

    config = PipelineConfig(
        doctor_id=doctor_id,
        file_path=file_path,
        doc_type=doc_type,
        specialty=specialty,
        publication_year=publication_year,
        trust_level=trust_level,
        enable_context_tagging=enable_context_tagging,
        document_id=document_id,
    )

    pipeline = _get_pipeline()
    result = _run_async(pipeline.run(config))

    logger.info(
        "Celery task complete: doc_id=%s chunks=%d elapsed=%.1fs",
        document_id, result.chunk_count, result.elapsed_seconds
    )

    return {
        "document_id": result.document_id,
        "filename": result.filename,
        "chunk_count": result.chunk_count,
        "total_tokens": result.total_tokens,
        "pages_loaded": result.pages_loaded,
        "elapsed_seconds": result.elapsed_seconds,
        "success": result.success,
        "errors": result.errors,
    }


def reindex_document_task(
    document_id: str,
    doctor_id: str,
    enable_context_tagging: bool = False,
) -> dict[str, Any]:
    """
    Re-index an existing document: delete old chunks, run pipeline again.
    Useful when the embedding model changes or context tagging is enabled retroactively.
    """
    logger.info("Reindex task: doc_id=%s", document_id)

    async def _reindex():
        from database import AsyncSessionLocal
        from models.chunk import Chunk
        from models.document import Document, DocumentStatus
        from sqlalchemy import delete, select
        import uuid

        async with AsyncSessionLocal() as session:
            # Fetch the document
            result = await session.execute(
                select(Document).where(Document.id == uuid.UUID(document_id))
            )
            doc = result.scalar_one_or_none()
            if not doc:
                raise ValueError(f"Document {document_id} not found")

            # Delete old chunks
            await session.execute(
                delete(Chunk).where(Chunk.document_id == uuid.UUID(document_id))
            )
            doc.status = DocumentStatus.PROCESSING
            doc.chunk_count = 0
            await session.commit()

            return doc.file_path

    file_path = _run_async(_reindex())

    return process_document_task(
        document_id=document_id,
        doctor_id=doctor_id,
        file_path=file_path,
        enable_context_tagging=enable_context_tagging,
    )


# ── Register with Celery (called after import) ────────────────────────────────
# We register lazily to avoid circular import at module load time.

def register_tasks(celery_app):
    """
    Bind the functions above as Celery tasks.
    Called once from celery_app.py after the Celery instance is created.
    """
    global process_document_task, reindex_document_task

    process_document_task = celery_app.task(
        bind=True,
        name="tasks.document_processing.process_document_task",
        max_retries=2,
        default_retry_delay=60,
        queue="ingestion",
    )(process_document_task)

    reindex_document_task = celery_app.task(
        bind=True,
        name="tasks.document_processing.reindex_document_task",
        max_retries=1,
        queue="ingestion",
    )(reindex_document_task)
