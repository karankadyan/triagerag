"""
Ingestion Pipeline — orchestrates the complete document → vector store flow.

Full pipeline (per document):
  1. Load     — Extract pages from PDF/DOCX/TXT via LoaderFactory
  2. Chunk    — Split pages into ~300-token chunks via RecursiveChunker
  3. Tag      — Enrich each chunk with LLM-generated context (optional)
  4. Embed    — Generate 768-dim vectors via nomic-embed-text
  5. Store    — Upsert Document record + insert Chunk rows into PostgreSQL

The pipeline is async-first so it can be triggered from:
  - FastAPI endpoint (Week 4)
  - Celery background task (Week 9)
  - CLI script (for bulk loading)

Usage:
    from ingestion.pipeline import IngestionPipeline, PipelineConfig

    config = PipelineConfig(doctor_id="...", file_path="/storage/sample.pdf")
    pipeline = IngestionPipeline.from_settings(get_settings())
    result = await pipeline.run(config)
    print(result.chunk_count, result.total_tokens)
"""
import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


# ── Config ────────────────────────────────────────────────────────────────────

@dataclass
class PipelineConfig:
    """
    Parameters for a single document ingestion run.

    Attributes:
        doctor_id       — UUID of the owning doctor (tenant isolation).
        file_path       — Absolute path to the source file.
        doc_type        — Optional document type hint (textbook/guideline/notes).
        specialty       — Medical specialty (e.g. "cardiology").
        publication_year— Year of publication (for trust scoring).
        trust_level     — "primary" | "standard" | "supplementary".
        chunk_size      — Characters per chunk (default 1200 ≈ 300 tokens).
        chunk_overlap   — Character overlap between chunks (default 200).
        enable_context_tagging — Whether to call LLM for contextual enrichment.
        document_id     — Pre-assigned UUID (auto-generated if None).
    """
    doctor_id: str
    file_path: str
    doc_type: Optional[str] = None
    specialty: Optional[str] = None
    publication_year: Optional[int] = None
    trust_level: str = "standard"
    chunk_size: int = 1200
    chunk_overlap: int = 200
    enable_context_tagging: bool = True
    document_id: Optional[str] = None


@dataclass
class PipelineResult:
    """Summary of a completed ingestion run — returned to the caller."""
    document_id: str
    filename: str
    chunk_count: int
    total_tokens: int
    pages_loaded: int
    context_tagging_enabled: bool
    elapsed_seconds: float
    errors: list[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return self.chunk_count > 0 and not self.errors


# ── Pipeline ──────────────────────────────────────────────────────────────────

class IngestionPipeline:
    """
    Orchestrates the full document → vector store ingestion pipeline.

    Design principles:
    - Each step is independently recoverable (errors are logged, not silently swallowed)
    - The Document DB record is created first so partial results are visible
    - Chunk insertion is batched to avoid holding large transactions open
    - Context tagging is optional — disabling it is ~10x faster (useful for bulk loads)
    """

    CHUNK_INSERT_BATCH = 20  # Insert chunks in batches to limit transaction size

    def __init__(
        self,
        embedder,
        context_tagger=None,
        db_session_factory=None,
    ):
        self.embedder = embedder
        self.context_tagger = context_tagger
        self.db_session_factory = db_session_factory

    @classmethod
    def from_settings(cls, settings, db_session_factory=None) -> "IngestionPipeline":
        """Build a pipeline from the app Settings object."""
        from .embedder import Embedder
        from .context_tagger import ContextTagger

        embedder = Embedder.from_settings(settings)
        context_tagger = ContextTagger(
            model=settings.ollama_chat_model,
            base_url=settings.ollama_base_url,
        )
        return cls(
            embedder=embedder,
            context_tagger=context_tagger,
            db_session_factory=db_session_factory,
        )

    async def run(self, config: PipelineConfig) -> PipelineResult:
        """
        Execute the full pipeline for one document.

        Raises on critical failures (bad file, DB error).
        Soft failures (context tagging timeout) are logged and the pipeline continues.
        """
        t0 = time.monotonic()
        errors: list[str] = []
        file_path = config.file_path
        filename = Path(file_path).name
        doc_id = config.document_id or str(uuid.uuid4())

        logger.info(
            "Pipeline start: doc_id=%s file=%s doctor=%s",
            doc_id, filename, config.doctor_id
        )

        # ── Step 1: Create Document record (status=processing) ─────────────────
        if self.db_session_factory:
            await self._upsert_document(doc_id, config, filename, status="processing")

        # ── Step 2: Load ───────────────────────────────────────────────────────
        from .loaders.loader_factory import LoaderFactory
        pages = LoaderFactory.load(file_path)
        logger.info("Loaded %d pages from %s", len(pages), filename)

        if not pages:
            err = f"No pages extracted from {filename}"
            logger.error(err)
            if self.db_session_factory:
                await self._mark_failed(doc_id, err)
            return PipelineResult(
                document_id=doc_id, filename=filename, chunk_count=0,
                total_tokens=0, pages_loaded=0,
                context_tagging_enabled=config.enable_context_tagging,
                elapsed_seconds=time.monotonic() - t0,
                errors=[err],
            )

        # ── Step 3: Chunk ──────────────────────────────────────────────────────
        from .chunkers.recursive_chunker import RecursiveChunker
        chunker = RecursiveChunker(
            chunk_size=config.chunk_size,
            chunk_overlap=config.chunk_overlap,
        )
        chunks = chunker.chunk(pages)
        logger.info("Chunker produced %d chunks", len(chunks))

        if not chunks:
            err = f"Chunker produced 0 chunks from {filename}"
            errors.append(err)
            if self.db_session_factory:
                await self._mark_failed(doc_id, err)
            return PipelineResult(
                document_id=doc_id, filename=filename, chunk_count=0,
                total_tokens=0, pages_loaded=len(pages),
                context_tagging_enabled=config.enable_context_tagging,
                elapsed_seconds=time.monotonic() - t0,
                errors=errors,
            )

        # ── Step 4: Context Tagging (optional) ─────────────────────────────────
        context_map: dict[int, str] = {}
        if config.enable_context_tagging and self.context_tagger:
            logger.info("Running context tagging on %d chunks...", len(chunks))
            doc_preview = self.context_tagger.build_doc_preview(pages)
            chunk_contents = [c.content for c in chunks]
            tag_results = await self.context_tagger.tag_chunks(chunk_contents, doc_preview)
            for tag in tag_results:
                if not tag.skipped and tag.context:
                    context_map[tag.chunk_index] = tag.context
            logger.info(
                "Context tagging done: %d/%d chunks tagged",
                len(context_map), len(chunks)
            )

        # Apply context to chunks
        for chunk in chunks:
            if chunk.chunk_index in context_map:
                chunk.context = context_map[chunk.chunk_index]

        # ── Step 5: Embed ──────────────────────────────────────────────────────
        logger.info("Embedding %d chunks...", len(chunks))
        embed_texts = [c.embedding_text() for c in chunks]
        try:
            vectors = self.embedder.embed_texts(embed_texts)
        except Exception as e:
            err = f"Embedding failed: {e}"
            logger.error(err)
            errors.append(err)
            if self.db_session_factory:
                await self._mark_failed(doc_id, err)
            raise

        # Attach embeddings to chunks
        for chunk, vector in zip(chunks, vectors):
            chunk.extra_metadata["embedding_dim"] = len(vector)

        # ── Step 6: Store ──────────────────────────────────────────────────────
        if self.db_session_factory:
            await self._insert_chunks(doc_id, config, chunks, vectors)
            total_tokens = sum(c.estimated_tokens for c in chunks)
            await self._mark_indexed(doc_id, len(chunks), total_tokens)
        else:
            logger.info(
                "No DB session factory — chunks NOT persisted (dry run mode)"
            )

        total_tokens = sum(c.estimated_tokens for c in chunks)
        elapsed = time.monotonic() - t0

        logger.info(
            "Pipeline complete: doc_id=%s chunks=%d tokens=%d elapsed=%.1fs",
            doc_id, len(chunks), total_tokens, elapsed
        )

        return PipelineResult(
            document_id=doc_id,
            filename=filename,
            chunk_count=len(chunks),
            total_tokens=total_tokens,
            pages_loaded=len(pages),
            context_tagging_enabled=config.enable_context_tagging and bool(self.context_tagger),
            elapsed_seconds=elapsed,
            errors=errors,
        )

    # ── DB helpers ─────────────────────────────────────────────────────────────

    async def _upsert_document(self, doc_id: str, config: PipelineConfig, filename: str, status: str):
        """Create or update the Document record."""
        import sys, os
        # Ensure API package is importable
        api_path = os.path.join(os.path.dirname(__file__), "..", "api")
        if api_path not in sys.path:
            sys.path.insert(0, os.path.abspath(api_path))

        from models.document import Document, DocumentStatus
        from sqlalchemy import select

        async with self.db_session_factory() as session:
            # Check if document already exists
            result = await session.execute(
                select(Document).where(Document.id == uuid.UUID(doc_id))
            )
            existing = result.scalar_one_or_none()

            if existing:
                existing.status = status
            else:
                doc = Document(
                    id=uuid.UUID(doc_id),
                    doctor_id=uuid.UUID(config.doctor_id),
                    filename=filename,
                    file_path=config.file_path,
                    file_type=Path(config.file_path).suffix.lstrip(".").lower(),
                    doc_type=config.doc_type,
                    specialty=config.specialty,
                    publication_year=config.publication_year,
                    trust_level=config.trust_level,
                    status=status,
                    chunk_count=0,
                )
                session.add(doc)
            await session.commit()

    async def _insert_chunks(self, doc_id: str, config: PipelineConfig, chunks, vectors):
        """Batch-upsert Chunk rows with their embeddings.

        Uses INSERT ... ON CONFLICT DO UPDATE so re-running the pipeline
        (e.g. after a Celery worker crash/retry) is safe — no duplicate chunks.
        Requires UNIQUE(document_id, chunk_index) constraint (migration 7a1f3e2b9c40).
        """
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        from models.chunk import Chunk

        async with self.db_session_factory() as session:
            for i in range(0, len(chunks), self.CHUNK_INSERT_BATCH):
                batch_chunks = chunks[i : i + self.CHUNK_INSERT_BATCH]
                batch_vectors = vectors[i : i + self.CHUNK_INSERT_BATCH]

                rows = [
                    {
                        "id": uuid.uuid4(),
                        "doctor_id": uuid.UUID(config.doctor_id),
                        "document_id": uuid.UUID(doc_id),
                        "content": chunk.content,
                        "context": chunk.context,
                        "embedding": vector,
                        "chunk_index": chunk.chunk_index,
                        "page_number": chunk.page_number,
                        "section_title": chunk.section_title,
                        "metadata": chunk.extra_metadata,
                    }
                    for chunk, vector in zip(batch_chunks, batch_vectors)
                ]

                stmt = pg_insert(Chunk.__table__).values(rows)
                stmt = stmt.on_conflict_do_update(
                    constraint="uq_chunks_document_id_chunk_index",
                    set_={
                        # Update everything except id, doctor_id, document_id, chunk_index
                        "content": stmt.excluded.content,
                        "context": stmt.excluded.context,
                        "embedding": stmt.excluded.embedding,
                        "page_number": stmt.excluded.page_number,
                        "section_title": stmt.excluded.section_title,
                        "metadata": stmt.excluded.metadata,
                    },
                )
                await session.execute(stmt)
                await session.commit()
                logger.debug(
                    "Upserted chunks batch %d-%d",
                    i, i + len(batch_chunks)
                )


    async def _mark_indexed(self, doc_id: str, chunk_count: int, total_tokens: int):
        """Update Document.status → 'indexed' and set chunk_count."""
        from models.document import Document, DocumentStatus
        from sqlalchemy import select

        async with self.db_session_factory() as session:
            result = await session.execute(
                select(Document).where(Document.id == uuid.UUID(doc_id))
            )
            doc = result.scalar_one_or_none()
            if doc:
                doc.status = DocumentStatus.INDEXED
                doc.chunk_count = chunk_count
                doc.error_message = None
                await session.commit()

    async def _mark_failed(self, doc_id: str, error_message: str):
        """Update Document.status → 'failed' and store the error."""
        from models.document import Document, DocumentStatus
        from sqlalchemy import select

        async with self.db_session_factory() as session:
            result = await session.execute(
                select(Document).where(Document.id == uuid.UUID(doc_id))
            )
            doc = result.scalar_one_or_none()
            if doc:
                doc.status = DocumentStatus.FAILED
                doc.error_message = error_message[:500]
                await session.commit()
