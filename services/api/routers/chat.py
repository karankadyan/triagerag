"""
Chat Router — RAG Q&A endpoint.

Week 5: simple vector-only retrieve → answer
Week 6: hybrid (vector + BM25 + RRF) retrieval
Week 7: replaced by LangGraph agent with self-correction
Week 8: review queue routing for low-confidence answers
Week 9: safety + PII masking nodes
Week 12: anonymous session limits (Redis) + AuditLog DB writes + patient auth
Week 13: RLS-enforced DB sessions, HMAC-signed anonymous cookies
Week 14: SSE streaming endpoint — token-by-token streaming + node progress events

Endpoints:
  POST /api/v1/chat/{doctor_id}         — Full RAG Q&A (blocking, backwards-compatible)
  POST /api/v1/chat/{doctor_id}/stream  — SSE streaming (Week 14)
  POST /api/v1/chat/{doctor_id}/debug   — Compare vector vs BM25 vs hybrid rankings
"""
import hashlib
import hmac
import json
import logging
import time
import uuid
from typing import Optional

import redis.asyncio as aioredis
from fastapi import APIRouter, Cookie, HTTPException, Request, Response
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/chat", tags=["Chat"])

DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"

# Anonymous session limit (from settings)
ANON_MSG_LIMIT = 3
ANON_TTL = 86400  # 24 hours


# ── Server-signed anonymous session helpers ─────────────────────────────────

def _sign_session_id(session_id: str) -> str:
    """
    Returns a signed token: `{session_id}.{hmac}` using the app's anon_session_secret.
    Stored in an HttpOnly cookie so the client cannot forge new IDs.
    """
    from config import get_settings
    secret = get_settings().anon_session_secret.encode()
    sig = hmac.new(secret, session_id.encode(), hashlib.sha256).hexdigest()[:16]
    return f"{session_id}.{sig}"


def _verify_and_extract_session_id(token: str) -> Optional[str]:
    """
    Verify an HMAC-signed session token. Returns the raw session_id or None if tampered.
    """
    try:
        session_id, _ = token.rsplit(".", 1)
        expected = _sign_session_id(session_id)
        if hmac.compare_digest(token, expected):
            return session_id
    except Exception:
        pass
    return None


# ── Schemas ───────────────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    query: str
    top_k: int = 5
    min_similarity: float = 0.3
    session_id: Optional[str] = None    # frontend-supplied anonymous session ID
    document_ids: Optional[list[str]] = None


class SourceChunk(BaseModel):
    chunk_id: str
    filename: str
    page_number: Optional[int]
    section_title: Optional[str]
    similarity: float
    preview: str


class ChatResponse(BaseModel):
    answer: str
    query: str
    sources: list[SourceChunk]
    model: str
    latency_ms: int
    chunks_retrieved: int
    had_context: bool
    doctor_id: str
    # Agent metadata
    grader_decision: str = "pending"
    grader_reasoning: str = ""
    retry_count: int = 0
    node_timings: dict = {}
    # Confidence + review queue
    confidence_score: float = 0.0
    confidence_level: str = "unknown"
    flagged_for_review: bool = False
    review_queue_id: Optional[str] = None
    trace_id: str = ""
    # Safety + PII
    emergency_detected: bool = False
    emergency_type: str = ""
    pii_found: bool = False
    # Session info
    anonymous: bool = True
    messages_remaining: Optional[int] = None   # None = unlimited (authenticated)


# ── Redis helper ──────────────────────────────────────────────────────────────

async def _get_redis() -> aioredis.Redis:
    from config import get_settings
    s = get_settings()
    return await aioredis.from_url(s.redis_url, decode_responses=True)


# ── Session resolution ────────────────────────────────────────────────────────

async def _resolve_session(
    body: ChatRequest,
    request: Request,
    doctor_id: str,
) -> tuple[Optional[str], Optional[str], bool]:
    """
    Resolve the caller's identity.

    Returns:
        (patient_id_str | None, session_id | None, is_authenticated)

    Side-effect: raises HTTPException(403) if anonymous limit exceeded.
    """
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    # 1. Check for patient session cookie
    patient_session_cookie = request.cookies.get("patient_session")
    auth_header = request.headers.get("Authorization", "")
    session_token = None
    if patient_session_cookie:
        session_token = patient_session_cookie
    elif auth_header.startswith("Bearer "):
        session_token = auth_header[7:]

    if session_token:
        redis = await _get_redis()
        try:
            patient_id_str = await redis.get(f"session:{session_token}")
            if patient_id_str:
                return patient_id_str, None, True
        finally:
            await redis.aclose()

    # 2. Anonymous path — resolve or issue server-signed session cookie
    #    PRIORITY: HttpOnly server-signed cookie > new ID (never trust body.session_id)
    raw_cookie = request.cookies.get("anon_session_id")
    session_id: Optional[str] = None

    if raw_cookie:
        # Verify the HMAC signature to prevent forgery
        session_id = _verify_and_extract_session_id(raw_cookie)
        if session_id is None:
            # Tampered cookie — treat as new anonymous visitor
            logger.warning("Tampered anon_session_id cookie detected from %s", request.client.host if request.client else "unknown")

    if session_id is None:
        # Issue a new server-generated session
        session_id = str(uuid.uuid4())

    # 3. Secondary IP-based counter (belt + suspenders against VPN/proxy abuse)
    client_ip = request.client.host if request.client else "unknown"
    ip_key = f"anon:ip:{client_ip}:doctor:{doctor_id}:count"
    session_key = f"anon:session:{session_id}:doctor:{doctor_id}:count"

    redis = await _get_redis()
    try:
        raw_session = await redis.get(session_key)
        session_count = int(raw_session) if raw_session else 0

        if session_count >= ANON_MSG_LIMIT:
            raise HTTPException(
                status_code=403,
                detail="FREE_LIMIT_REACHED",
            )

        # Increment both session and IP counters
        pipe = redis.pipeline()
        pipe.incr(session_key)
        pipe.expire(session_key, ANON_TTL)
        pipe.incr(ip_key)
        pipe.expire(ip_key, ANON_TTL)
        await pipe.execute()

        return None, session_id, False
    finally:
        await redis.aclose()


# ── Audit log write ───────────────────────────────────────────────────────────

async def _write_audit_log(
    *,
    doctor_id: str,
    patient_id: Optional[str],
    session_id: Optional[str],
    raw_query: str,
    final_state: dict,
    latency_ms: int,
):
    """Persist a row to audit_logs after each chat response."""
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.audit_log import AuditLog

    try:
        async with AsyncSessionLocal() as session:
            log = AuditLog(
                doctor_id=uuid.UUID(doctor_id),
                patient_id=uuid.UUID(patient_id) if patient_id else None,
                session_id=session_id,
                raw_query=raw_query,
                rewritten_query=final_state.get("rewritten_query"),
                answer=final_state.get("answer"),
                confidence_score=final_state.get("confidence_score"),
                was_flagged=final_state.get("flagged_for_review", False),
                emergency_triggered=final_state.get("emergency_detected", False),
                retry_count=final_state.get("retry_count", 0),
                latency_ms=latency_ms,
            )
            session.add(log)
            await session.commit()
    except Exception as exc:
        logger.warning("Failed to write audit log: %s", exc)


# ── Endpoint ──────────────────────────────────────────────────────────────────

@router.post("/{doctor_id}", response_model=ChatResponse)
async def chat(
    doctor_id: str,
    body: ChatRequest,
    request: Request,
    response: Response,
):
    """
    Ask a medical question and get a grounded answer from the doctor's knowledge base.

    **Week 12 additions:**
    - Anonymous sessions: 3 free messages per device per doctor, tracked in Redis.
      After the limit, returns HTTP 403 `FREE_LIMIT_REACHED`.
    - Authenticated patients (via patient_session cookie) have unlimited messages.
    - Every response is persisted to audit_logs in Postgres.

    **Agent Pipeline (Week 9 LangGraph):**
      safety → sanitizer → retriever → grader → [rewriter↺ | validator → generator → disclaimer | fallback] → END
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

    # ── Session + limit check ──────────────────────────────────────────────────
    patient_id, session_id, is_authenticated = await _resolve_session(body, request, doctor_id)

    # Echo back anonymous session_id as a SERVER-SIGNED HttpOnly cookie
    # so the client cannot read or forge it (Week 13 hardening)
    if session_id and not is_authenticated:
        signed_token = _sign_session_id(session_id)
        response.set_cookie(
            key="anon_session_id",
            value=signed_token,
            max_age=ANON_TTL,
            httponly=True,    # NOT readable by JS — prevents client-side forgery
            samesite="lax",
            secure=False,     # set True in production with HTTPS
        )

    t0 = time.monotonic()

    # ── Run agent ─────────────────────────────────────────────────────────────
    try:
        from agent.graph import run_agent
        final_state = await run_agent(
            query=body.query,
            doctor_id=DEV_DOCTOR_ID,
            top_k=body.top_k,
            document_ids=body.document_ids,
            max_retries=2,
            trace=True,
        )
    except Exception as e:
        logger.error("Agent graph failed: %s", e, exc_info=True)
        raise HTTPException(status_code=503, detail=f"Agent error: {e}")

    total_latency = int((time.monotonic() - t0) * 1000)

    # ── Confidence label ───────────────────────────────────────────────────────
    conf = final_state.get("confidence_score", 0.0)
    if conf >= 0.7:
        confidence_level = "high"
    elif conf >= 0.4:
        confidence_level = "medium"
    else:
        confidence_level = "low"

    # ── Persist audit log (fire-and-forget style — no await failure blocks response) ──
    await _write_audit_log(
        doctor_id=DEV_DOCTOR_ID,
        patient_id=patient_id,
        session_id=session_id,
        raw_query=body.query,
        final_state=final_state,
        latency_ms=total_latency,
    )

    # ── Compute messages remaining for anonymous users ─────────────────────────
    messages_remaining: Optional[int] = None
    if not is_authenticated and session_id:
        redis = await _get_redis()
        try:
            raw = await redis.get(f"anon:session:{session_id}:doctor:{doctor_id}:count")
            used = int(raw) if raw else 1
            messages_remaining = max(0, ANON_MSG_LIMIT - used)
        except Exception:
            pass
        finally:
            await redis.aclose()

    # ── Build sources ──────────────────────────────────────────────────────────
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
        anonymous=not is_authenticated,
        messages_remaining=messages_remaining,
    )


# ── Week 14: SSE Streaming Endpoint ──────────────────────────────────────────

@router.post("/{doctor_id}/stream", tags=["Chat"])
async def chat_stream(doctor_id: str, body: ChatRequest, request: Request, response: Response):
    """
    SSE streaming endpoint — returns Server-Sent Events so the patient sees
    node-level progress and token-by-token text streaming instead of a 30-90s spinner.

    Event stream format:
      data: {"type": "start",   "trace_id": "...", "query": "..."}
      data: {"type": "node",    "node": "retriever_node", "label": "Searching...", "seq": 1}
      data: {"type": "token",   "token": "The medication..."}
      data: {"type": "done",    "answer": "...", "sources": [...], ...}
      data: {"type": "error",   "message": "..."}

    Kept alongside the original POST /{doctor_id} for backwards compatibility.
    """
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    services_path = os.path.abspath(os.path.join(api_path, ".."))
    for p in [api_path, services_path]:
        if p not in sys.path:
            sys.path.insert(0, p)

    from config import get_settings
    from database import get_db_with_tenant
    from models.audit_log import AuditLog
    from agent.graph import run_agent_stream

    settings = get_settings()

    # ── Resolve doctor_id (dev bypass) ────────────────────────────────────────
    resolved_doctor_id = str(doctor_id) if doctor_id else DEV_DOCTOR_ID

    if not body.query.strip():
        raise HTTPException(status_code=422, detail="Query cannot be empty")

    # ── Session + rate limit (reuse same logic as sync endpoint) ─────────────
    patient_id, session_id, is_authenticated = await _resolve_session(
        body=body, request=request, doctor_id=resolved_doctor_id,
    )

    if not is_authenticated:
        redis = await _get_redis()
        try:
            count_key = f"anon:session:{session_id}:doctor:{resolved_doctor_id}:count"
            used = await redis.incr(count_key)
            if used == 1:
                await redis.expire(count_key, ANON_TTL)
            if used > ANON_MSG_LIMIT:
                raise HTTPException(status_code=403, detail="FREE_LIMIT_REACHED")
        finally:
            await redis.aclose()

    trace_id = str(uuid.uuid4())
    start_ts = time.time()

    async def _event_generator():
        final_done_payload = None
        streamed_answer = ""

        async for raw_json in run_agent_stream(
            query=body.query,
            doctor_id=resolved_doctor_id,
            top_k=body.top_k,
            document_ids=body.document_ids,
            trace_id=trace_id,
        ):
            # Forward every event to the SSE stream
            yield {"data": raw_json}

            # Accumulate token text + capture done payload for audit log
            try:
                payload = json.loads(raw_json)
                if payload.get("type") == "token":
                    streamed_answer += payload.get("token", "")
                elif payload.get("type") == "done":
                    final_done_payload = payload
            except Exception:
                pass

        # ── Write audit_log AFTER streaming completes ─────────────────────────
        try:
            total_latency_ms = int((time.time() - start_ts) * 1000)
            answer_to_log = (
                final_done_payload.get("answer", streamed_answer)
                if final_done_payload else streamed_answer
            ) or "No answer generated."

            doctor_uuid = uuid.UUID(resolved_doctor_id)
            async with get_db_with_tenant(doctor_uuid) as db:
                log = AuditLog(
                    doctor_id=doctor_uuid,
                    session_id=session_id,
                    raw_query=body.query,
                    rewritten_query=final_done_payload.get("grader_decision") if final_done_payload else None,
                    answer=answer_to_log,
                    confidence_score=final_done_payload.get("confidence_score") if final_done_payload else None,
                    was_flagged=final_done_payload.get("flagged_for_review", False) if final_done_payload else False,
                    emergency_triggered=final_done_payload.get("emergency_detected", False) if final_done_payload else False,
                    retry_count=final_done_payload.get("retry_count", 0) if final_done_payload else 0,
                    latency_ms=total_latency_ms,
                    trace_id=uuid.UUID(trace_id),
                )
                db.add(log)
        except Exception as exc:
            logger.error("chat_stream audit_log write failed: %s", exc)

    return EventSourceResponse(_event_generator())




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
    fts_top: list[DebugRankEntry]        # Week 15: was bm25_top (now Postgres FTS)
    hybrid_top: list[DebugRankEntry]
    note: str = "similarity field = cosine for vector, normalized ts_rank_cd for FTS, RRF score for hybrid"


@router.post("/{doctor_id}/debug", response_model=DebugResponse, tags=["Debug"])
async def chat_debug(doctor_id: str, body: ChatRequest):
    """Compare vector-only vs Postgres FTS vs hybrid RRF rankings for the same query."""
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
        fts_top=fmt_list(debug_data["fts_top"]),        # Week 15: was bm25_top
        hybrid_top=fmt_list(debug_data["hybrid_top"], use_fused=True),
    )
