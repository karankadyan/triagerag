"""
Chat Router — Basic RAG Q&A endpoint (Week 5).

This is the core product feature: a doctor's patient asks a question,
the system retrieves relevant chunks from the doctor's knowledge base,
and returns a grounded answer with citations.

Week 5: simple single-turn retrieve → answer pipeline
Week 7: replaced by LangGraph agent with self-correction
Week 8: adds review queue routing for low-confidence answers

Endpoint:
  POST /api/v1/chat/{doctor_id}
"""
import logging
import time
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/chat", tags=["Chat"])

DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"


# ── Schemas ───────────────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    query: str
    top_k: int = 5
    min_similarity: float = 0.3
    document_ids: Optional[list[str]] = None  # Optional: limit search to specific docs


class SourceChunk(BaseModel):
    chunk_id: str
    filename: str
    page_number: Optional[int]
    section_title: Optional[str]
    similarity: float
    preview: str  # First 200 chars of content


class ChatResponse(BaseModel):
    answer: str
    query: str
    sources: list[SourceChunk]
    model: str
    latency_ms: int
    chunks_retrieved: int
    had_context: bool
    doctor_id: str


# ── Endpoint ──────────────────────────────────────────────────────────────────

@router.post("/{doctor_id}", response_model=ChatResponse)
async def chat(doctor_id: str, body: ChatRequest):
    """
    Ask a medical question and get a grounded answer from the doctor's knowledge base.

    Pipeline:
      1. Embed the query (nomic-embed-text)
      2. Retrieve top-K most relevant chunks from the doctor's vector store
      3. Build a grounded prompt with the retrieved context
      4. Generate an answer using the local LLM (llama3.2:3b)
      5. Return the answer with source citations

    The doctor_id in the URL scopes the search to that doctor's documents only.
    Currently using the dev doctor ID — Week 13 adds JWT auth.

    **Typical latency:** 5–30s (mostly LLM generation time)
    """
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    services_path = os.path.abspath(os.path.join(api_path, ".."))
    for p in [api_path, services_path]:
        if p not in sys.path:
            sys.path.insert(0, p)

    from config import get_settings
    from database import AsyncSessionLocal, AsyncSessionLocal as db_factory
    from ingestion.embedder import Embedder
    from rag.retriever import VectorRetriever
    from rag.prompt_builder import build_prompt
    from rag.generator import Generator

    settings = get_settings()

    if not body.query.strip():
        raise HTTPException(status_code=422, detail="Query cannot be empty")

    # Validate + resolve doctor_id (dev: use hardcoded dev doctor)
    resolved_doctor_id = DEV_DOCTOR_ID
    try:
        uuid.UUID(doctor_id)  # Validate format
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid doctor_id format")

    t0 = time.monotonic()

    # ── Step 1: Retrieve ──────────────────────────────────────────────────────
    embedder = Embedder.from_settings(settings)
    retriever = VectorRetriever(
        db_session_factory=db_factory,
        embedder=embedder,
        top_k=body.top_k,
        min_similarity=body.min_similarity,
    )

    try:
        chunks = await retriever.retrieve(
            query=body.query,
            doctor_id=resolved_doctor_id,
            document_ids=body.document_ids,
        )
    except Exception as e:
        logger.error("Retrieval failed: %s", e)
        raise HTTPException(status_code=503, detail=f"Retrieval error: {e}")

    # ── Step 2: Build prompt ──────────────────────────────────────────────────
    prompt = build_prompt(
        query=body.query,
        chunks=chunks,
        disclaimer=None,  # Week 10: load from Doctor.disclaimer
    )

    logger.info(
        "Chat: query=%r retrieved=%d chunks_in_prompt=%d total_chars=%d",
        body.query[:50], len(chunks), prompt.chunks_used, prompt.total_chars
    )

    # ── Step 3: Generate ──────────────────────────────────────────────────────
    generator = Generator.from_settings(settings)

    try:
        result = await generator.generate(
            system_prompt=prompt.system,
            user_prompt=prompt.user,
            chunks_used=prompt.chunks_used,
            had_context=prompt.has_context,
        )
    except TimeoutError as e:
        raise HTTPException(status_code=504, detail=str(e))
    except Exception as e:
        logger.error("Generation failed: %s", e)
        raise HTTPException(status_code=503, detail=f"LLM generation error: {e}")

    total_latency = int((time.monotonic() - t0) * 1000)

    # ── Step 4: Build response ────────────────────────────────────────────────
    sources = [
        SourceChunk(
            chunk_id=c.chunk_id,
            filename=c.filename,
            page_number=c.page_number,
            section_title=c.section_title,
            similarity=c.similarity,
            preview=c.content[:200] + ("..." if len(c.content) > 200 else ""),
        )
        for c in chunks[:prompt.chunks_used]
    ]

    return ChatResponse(
        answer=result.answer,
        query=body.query,
        sources=sources,
        model=result.model,
        latency_ms=total_latency,
        chunks_retrieved=len(chunks),
        had_context=result.had_context,
        doctor_id=resolved_doctor_id,
    )
