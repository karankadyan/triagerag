"""
Chat Router — RAG Q&A endpoint (Week 5 base, Week 6 upgraded to hybrid retrieval).

Week 5: simple vector-only retrieve → answer
Week 6: hybrid (vector + BM25 + RRF) retrieval for higher accuracy
Week 7: replaced by LangGraph agent with self-correction
Week 8: adds review queue routing for low-confidence answers

Endpoints:
  POST /api/v1/chat/{doctor_id}         — Full RAG Q&A
  POST /api/v1/chat/{doctor_id}/debug   — Compare vector vs BM25 vs hybrid rankings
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
    # Week 7+: agent metadata
    grader_decision: str = "pending"
    grader_reasoning: str = ""
    retry_count: int = 0
    node_timings: dict = {}
    # Week 8: confidence + review queue
    confidence_score: float = 0.0
    confidence_level: str = "unknown"   # "high" | "medium" | "low" (patient-facing)
    flagged_for_review: bool = False
    review_queue_id: Optional[str] = None
    trace_id: str = ""
    # Week 9: safety + PII
    emergency_detected: bool = False
    emergency_type: str = ""
    pii_found: bool = False


# ── Endpoint ──────────────────────────────────────────────────────────────────

@router.post("/{doctor_id}", response_model=ChatResponse)
async def chat(doctor_id: str, body: ChatRequest):
    """
    Ask a medical question and get a grounded answer from the doctor's knowledge base.

    **Week 7 Agent Pipeline (LangGraph):**
      START → retriever_node (hybrid search)
            → grader_node (relevance check — short-circuits if irrelevant)
            → generator_node (llama3.2:3b answer generation)
            → END

    The response includes grader_decision and node_timings so you can see
    exactly what the agent decided and how long each step took.

    The doctor_id in the URL scopes the search to that doctor's documents only.
    Week 13 adds JWT auth — for now the dev doctor ID is used.

    **Typical latency:** 20–40s (retrieval + grading + generation in sequence)
    """
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    services_path = os.path.abspath(os.path.join(api_path, ".."))
    agent_path = os.path.abspath(os.path.join(services_path, "agent"))
    for p in [api_path, services_path, agent_path]:
        if p not in sys.path:
            sys.path.insert(0, p)

    if not body.query.strip():
        raise HTTPException(status_code=422, detail="Query cannot be empty")

    try:
        uuid.UUID(doctor_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid doctor_id format")

    t0 = time.monotonic()

    # ── Run the agent graph ────────────────────────────────────────────────────
    try:
        from agent.graph import run_agent
        final_state = await run_agent(
            query=body.query,
            doctor_id=DEV_DOCTOR_ID,
            top_k=body.top_k,
            document_ids=body.document_ids,
            max_retries=2,   # Week 10: read from doctor.max_retries
            trace=True,
        )
    except Exception as e:
        logger.error("Agent graph failed: %s", e, exc_info=True)
        raise HTTPException(status_code=503, detail=f"Agent error: {e}")

    total_latency = int((time.monotonic() - t0) * 1000)

    # ── Confidence level (patient-facing qualitative label) ────────────────────
    conf = final_state.get("confidence_score", 0.0)
    if conf >= 0.7:
        confidence_level = "high"
    elif conf >= 0.4:
        confidence_level = "medium"
    else:
        confidence_level = "low"

    # ── Build API response from final state ────────────────────────────────────
    sources = [
        SourceChunk(
            chunk_id=s.get("chunk_id", ""),
            filename=s.get("filename", ""),
            page_number=s.get("page_number"),
            section_title=s.get("section_title"),
            similarity=s.get("similarity", 0.0),
            preview=s.get("preview", ""),
        )
        for s in final_state.get("sources", [])
    ]

    return ChatResponse(
        answer=final_state.get("answer", "No answer generated."),
        query=body.query,
        sources=sources,
        model=final_state.get("model", "unknown"),
        latency_ms=total_latency,
        chunks_retrieved=len(final_state.get("retrieved_chunks", [])),
        had_context=final_state.get("had_context", False),
        doctor_id=DEV_DOCTOR_ID,
        grader_decision=final_state.get("grader_decision", "pending"),
        grader_reasoning=final_state.get("grader_reasoning", ""),
        retry_count=final_state.get("retry_count", 0),
        node_timings=final_state.get("node_timings", {}),
        confidence_score=conf,
        confidence_level=confidence_level,
        flagged_for_review=final_state.get("flagged_for_review", False),
        review_queue_id=final_state.get("review_queue_id"),
        trace_id=final_state.get("trace_id", ""),
        emergency_detected=final_state.get("emergency_detected", False),
        emergency_type=final_state.get("emergency_type", ""),
        pii_found=final_state.get("pii_found", False),
    )


# ── Debug: side-by-side retrieval comparison ──────────────────────────────────

class DebugRankEntry(BaseModel):
    rank: int
    chunk_id: str
    filename: str
    page_number: Optional[int]
    score: float
    preview: str


class DebugResponse(BaseModel):
    query: str
    vector_top: list[DebugRankEntry]
    bm25_top: list[DebugRankEntry]
    hybrid_top: list[DebugRankEntry]
    note: str = "similarity field = cosine for vector, normalized BM25 for sparse, RRF score for hybrid"


@router.post("/{doctor_id}/debug", response_model=DebugResponse, tags=["Debug"])
async def chat_debug(doctor_id: str, body: ChatRequest):
    """
    Compare vector-only vs BM25-only vs hybrid RRF rankings for the same query.

    Use this to understand retrieval quality and tune parameters.
    No LLM generation is performed — purely retrieval comparison.

    Example use case:
      - Query: "lisinopril" → BM25 should rank exact mentions higher than vector
      - Query: "what medications lower blood pressure?" → vector should rank semantically
      - Hybrid should combine the best of both
    """
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    services_path = os.path.abspath(os.path.join(api_path, ".."))
    for p in [api_path, services_path]:
        if p not in sys.path:
            sys.path.insert(0, p)

    from config import get_settings
    from database import AsyncSessionLocal as db_factory
    from rag.hybrid_retriever import HybridRetriever

    if not body.query.strip():
        raise HTTPException(status_code=422, detail="Query cannot be empty")

    settings = get_settings()
    retriever = HybridRetriever.from_settings(settings, db_session_factory=db_factory)

    debug_data = await retriever.retrieve_with_debug(
        query=body.query,
        doctor_id=DEV_DOCTOR_ID,
        top_k=body.top_k,
    )

    def fmt_list(items, use_fused=False) -> list[DebugRankEntry]:
        result = []
        for i, item in enumerate(items):
            if use_fused:
                chunk = item.chunk
                score = item.rrf_score
            else:
                chunk = item
                score = item.similarity
            result.append(DebugRankEntry(
                rank=i + 1,
                chunk_id=chunk.chunk_id[:8] + "...",
                filename=chunk.filename,
                page_number=chunk.page_number,
                score=round(score, 5),
                preview=chunk.content[:100] + "...",
            ))
        return result

    return DebugResponse(
        query=body.query,
        vector_top=fmt_list(debug_data["vector_top"]),
        bm25_top=fmt_list(debug_data["bm25_top"]),
        hybrid_top=fmt_list(debug_data["hybrid_top"], use_fused=True),
    )
