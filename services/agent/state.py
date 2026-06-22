"""
Agent State — the single source of truth that flows through the LangGraph graph.

TypedDict keeps the state flat and serializable (required by LangGraph's
checkpoint serializer). All values must be JSON-serializable.

Design principles:
  - All nodes READ from state and RETURN a dict of partial updates
  - Nodes never mutate state in-place (LangGraph merges the returned dict)
  - Optional fields allow nodes to be skipped (e.g. grader short-circuit)
  - node_timings captures per-node latency for performance debugging

State flow:
  START
    ↓ (query, doctor_id injected)
  safety_node
    ├─ emergency_detected=True  → END (returns emergency response)
    └─ emergency_detected=False
      ↓
  input_sanitizer_node
    ↓ (sanitized_query populated, PII masked)
  retriever_node
    ↓ (retrieved_chunks populated)
  grader_node
    ↓ (grader_decision: "relevant" | "not_relevant")
    ├─ "relevant"     → output_validator_node → generator_node → disclaimer_appender_node → END
    └─ "not_relevant" → (retry_count < max_retries) → query_rewriter_node → retriever_node
                      → (retry_count >= max_retries) → fallback_node → END

Week 7: sequential blueprint
Week 8: adds retry_count loop, query_rewriter_node, output_validator_node
Week 9: adds safety_node, input_sanitizer_node, disclaimer_appender_node
"""
from __future__ import annotations

import uuid as _uuid
from typing import Optional, TypedDict


class AgentState(TypedDict):
    """
    The complete state dictionary passed between all graph nodes.

    All fields should have a default so nodes can be tested in isolation.
    """

    # ── Input (set at graph entry) ─────────────────────────────────────────
    query: str                          # Original user question
    doctor_id: str                      # Tenant ID for retrieval scoping
    top_k: int                          # How many chunks to retrieve
    document_ids: Optional[list[str]]   # Whitelist of document IDs (None = all)

    # ── Retriever output ───────────────────────────────────────────────────
    retrieved_chunks: list[dict]        # Serialized RetrievedChunk dicts
    # Each dict has: chunk_id, document_id, filename, content, context,
    #               page_number, section_title, similarity, trust_level

    # ── Grader output ──────────────────────────────────────────────────────
    grader_decision: str                # "relevant" | "not_relevant" | "pending"
    grader_reasoning: str               # Short explanation of grading decision
    chunks_relevant_count: int          # Number of chunks grader found relevant

    # ── Generator output ───────────────────────────────────────────────────
    answer: str                         # Final generated answer
    had_context: bool                   # Whether retrieval found useful context
    sources: list[dict]                 # Chunks used in generation (for citations)

    # ── Output Validator output (Week 8) ──────────────────────────────────
    confidence_score: float                 # 0.0–1.0 derived from chunk similarity scores
    flagged_for_review: bool                # True if written to review_queue
    review_queue_id: Optional[str]          # UUID of review_queue row (if flagged)

    # ── Control flow (retry loop) ─────────────────────────────────────────
    retry_count: int                        # Number of query rewrites attempted
    max_retries: int                        # Max rewrites before giving up (from doctor settings)
    rewritten_query: Optional[str]          # Latest rewritten query (used by retriever)
    rewrite_history: list[str]              # All rewritten queries (for review_queue storage)

    # ── Safety / Emergency output (Week 9) ──────────────────────────────────
    emergency_detected: bool                # True if safety_node detected an emergency
    emergency_type: str                     # "cardiac" | "stroke" | "mental_health" | etc.
    emergency_response: str                 # Ready-made emergency message

    # ── Input Sanitizer output (Week 9) ───────────────────────────────────────
    sanitized_query: Optional[str]          # Query with PII masked (used by retriever)
    pii_found: bool                         # Whether any PII was detected
    pii_types: list[str]                    # Entity types found (PERSON, PHONE, EMAIL...)

    # ── Metadata ───────────────────────────────────────────────────────────
    model: str                              # LLM model used for generation
    node_timings: dict[str, int]            # {node_name: latency_ms}
    graph_version: str                      # "week7" | "week8" | "week9" | etc.
    trace_id: str                           # Shared ID: logs + audit_log + LangSmith (Issue 21)


def initial_state(
    query: str,
    doctor_id: str,
    top_k: int = 5,
    document_ids: Optional[list[str]] = None,
    trace_id: Optional[str] = None,
    max_retries: int = 2,
) -> AgentState:
    """Build a fresh state dict to start a graph run."""
    return AgentState(
        # Input
        query=query,
        doctor_id=doctor_id,
        top_k=top_k,
        document_ids=document_ids,
        # Retrieval
        retrieved_chunks=[],
        # Grading
        grader_decision="pending",
        grader_reasoning="",
        chunks_relevant_count=0,
        # Generation
        answer="",
        had_context=False,
        sources=[],
        # Output validation (Week 8)
        confidence_score=0.0,
        flagged_for_review=False,
        review_queue_id=None,
        # Control flow
        retry_count=0,
        max_retries=max_retries,
        rewritten_query=None,
        rewrite_history=[],
        # Safety (Week 9)
        emergency_detected=False,
        emergency_type="",
        emergency_response="",
        # PII sanitizer (Week 9)
        sanitized_query=None,
        pii_found=False,
        pii_types=[],
        # Metadata
        model="",
        node_timings={},
        graph_version="week9",
        trace_id=trace_id or str(_uuid.uuid4()),
    )
