"""
Ingest Router — Week 4 document ingestion endpoint.

Endpoints:
  POST /api/v1/ingest          — Upload a document and kick off the pipeline
  GET  /api/v1/ingest/{doc_id} — Check the processing status of a document
  POST /api/v1/ingest/search   — Similarity search against ingested chunks

All endpoints require X-Doctor-ID header (tenant isolation enforced by middleware).
"""
import logging
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select, text

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/ingest", tags=["Ingestion"])

DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"


# ── Request / Response schemas ────────────────────────────────────────────────

class IngestResponse(BaseModel):
    document_id: str
    filename: str
    status: str
    chunk_count: int
    total_tokens: int
    pages_loaded: int
    elapsed_seconds: float
    context_tagging_enabled: bool
    message: str


class DocumentStatusResponse(BaseModel):
    document_id: str
    filename: str
    status: str
    chunk_count: int


class SearchRequest(BaseModel):
    query: str
    limit: int = 5
    min_similarity: float = 0.0


class SearchResult(BaseModel):
    chunk_id: str
    content: str
    context: Optional[str]
    page_number: Optional[int]
    section_title: Optional[str]
    similarity: float
    document_id: str
    filename: Optional[str] = None


class SearchResponse(BaseModel):
    query: str
    results: list[SearchResult]
    total_found: int


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("", response_model=IngestResponse, status_code=status.HTTP_201_CREATED)
async def ingest_document(
    file: UploadFile = File(..., description="PDF, DOCX, or TXT document to ingest"),
    doc_type: Optional[str] = Form(None, description="textbook | guideline | research | notes"),
    specialty: Optional[str] = Form(None, description="Medical specialty"),
    publication_year: Optional[int] = Form(None),
    trust_level: str = Form("standard", description="primary | standard | supplementary"),
    enable_context_tagging: bool = Form(True),
    doctor_id_header: Optional[str] = None,
):
    """
    Upload a medical document and run the full ingestion pipeline:
    Load → Chunk → Context Tag → Embed → Store in pgvector.

    The response includes the document_id which can be used to check status
    or run similarity search.

    In development, uses X-Doctor-ID header for tenant identification.
    In production, this will use the authenticated doctor's ID from JWT.

    **Note:** Context tagging calls the local LLM for each chunk (~2-5s/chunk).
    Disable with enable_context_tagging=false for faster test ingestion.
    """
    import sys, os
    api_path = os.path.join(os.path.dirname(__file__), "..")
    ingestion_path = os.path.join(os.path.dirname(__file__), "..", "..", "ingestion")
    for p in [api_path, ingestion_path]:
        abs_p = os.path.abspath(p)
        if abs_p not in sys.path:
            sys.path.insert(0, abs_p)

    from config import get_settings
    from database import AsyncSessionLocal
    from ingestion.pipeline import IngestionPipeline, PipelineConfig

    settings = get_settings()

    # Validate file type
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in [".pdf", ".docx", ".doc", ".txt", ".md"]:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported file type: {suffix!r}. Use PDF, DOCX, or TXT.",
        )

    # Save uploaded file to local storage
    storage_path = Path(settings.local_storage_path)
    storage_path.mkdir(parents=True, exist_ok=True)

    doc_id = str(uuid.uuid4())
    safe_filename = f"{doc_id}_{Path(file.filename).name}"
    dest_path = storage_path / safe_filename

    try:
        content = await file.read()
        dest_path.write_bytes(content)
        logger.info("Saved uploaded file: %s (%d bytes)", dest_path, len(content))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to save file: {e}")

    # Use dev doctor ID if no auth yet (Week 4 — auth comes in Week 13)
    doctor_id = DEV_DOCTOR_ID

    # Build and run pipeline
    pipeline = IngestionPipeline.from_settings(
        settings,
        db_session_factory=AsyncSessionLocal,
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

    try:
        result = await pipeline.run(config)
    except Exception as e:
        logger.error("Pipeline failed for %s: %s", file.filename, e)
        raise HTTPException(status_code=500, detail=f"Ingestion failed: {e}")

    if not result.success:
        raise HTTPException(
            status_code=500,
            detail=f"Pipeline completed with errors: {result.errors}",
        )

    return IngestResponse(
        document_id=result.document_id,
        filename=result.filename,
        status="indexed",
        chunk_count=result.chunk_count,
        total_tokens=result.total_tokens,
        pages_loaded=result.pages_loaded,
        elapsed_seconds=round(result.elapsed_seconds, 2),
        context_tagging_enabled=result.context_tagging_enabled,
        message=f"Successfully indexed {result.chunk_count} chunks from {result.filename}",
    )


@router.get("/{document_id}", response_model=DocumentStatusResponse)
async def get_document_status(document_id: str):
    """Check the processing status of an ingested document."""
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.document import Document

    try:
        doc_uuid = uuid.UUID(document_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid document_id format")

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Document).where(Document.id == doc_uuid)
        )
        doc = result.scalar_one_or_none()

    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    return DocumentStatusResponse(
        document_id=str(doc.id),
        filename=doc.filename,
        status=doc.status,
        chunk_count=doc.chunk_count,
    )


@router.post("/search", response_model=SearchResponse)
async def similarity_search(body: SearchRequest):
    """
    Run a cosine similarity search against all indexed chunks for the current doctor.

    Returns the top-k most relevant chunks for the given query.

    This is the core retrieval engine used by the chat API (Week 6+).
    """
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    services_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    for p in [api_path, services_path]:
        if p not in sys.path:
            sys.path.insert(0, p)

    from config import get_settings
    from database import AsyncSessionLocal
    from models.chunk import Chunk
    from models.document import Document
    from ingestion.embedder import Embedder

    settings = get_settings()

    if not body.query.strip():
        raise HTTPException(status_code=422, detail="Query cannot be empty")

    # Embed the query
    embedder = Embedder.from_settings(settings)
    try:
        query_vector = embedder.embed_query(body.query)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Embedding service unavailable: {e}")

    doctor_id = uuid.UUID(DEV_DOCTOR_ID)

    # pgvector cosine similarity search using the <=> operator
    # Lower value = more similar (cosine distance); we convert to similarity = 1 - distance
    async with AsyncSessionLocal() as session:
        sql = text("""
            SELECT
                c.id,
                c.content,
                c.context,
                c.page_number,
                c.section_title,
                c.document_id,
                d.filename,
                1 - (c.embedding <=> CAST(:query_vec AS vector)) AS similarity
            FROM chunks c
            LEFT JOIN documents d ON c.document_id = d.id
            WHERE c.doctor_id = :doctor_id
            ORDER BY c.embedding <=> CAST(:query_vec AS vector)
            LIMIT :limit
        """)

        result = await session.execute(
            sql,
            {
                "query_vec": str(query_vector),
                "doctor_id": str(doctor_id),
                "limit": body.limit,
            },
        )
        rows = result.fetchall()

    results = [
        SearchResult(
            chunk_id=str(row.id),
            content=row.content,
            context=row.context,
            page_number=row.page_number,
            section_title=row.section_title,
            similarity=round(float(row.similarity), 4),
            document_id=str(row.document_id),
            filename=row.filename,
        )
        for row in rows
        if float(row.similarity) >= body.min_similarity
    ]

    return SearchResponse(
        query=body.query,
        results=results,
        total_found=len(results),
    )
