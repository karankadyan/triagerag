"""
RetrieverNode — the first node in the agent graph.

Responsibilities:
  1. Call the HybridRetriever with the current query (or rewritten_query in Week 8)
  2. Serialize the RetrievedChunk objects into plain dicts for the state
  3. Return state updates: retrieved_chunks, node_timings

Why serialize to dicts?
  LangGraph's state must be JSON-serializable for checkpointing and tracing.
  RetrievedChunk dataclass objects are not serializable, so we convert them here.
  The GraderNode and GeneratorNode work with these plain dicts.
"""
import logging
import sys
import os
import time
from typing import Any

logger = logging.getLogger(__name__)

# Ensure the API service is importable from the agent package
_api_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "api"))
_services_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for _p in [_api_dir, _services_dir]:
    if _p not in sys.path:
        sys.path.insert(0, _p)


async def retriever_node(state: dict) -> dict[str, Any]:
    """
    LangGraph node: hybrid retrieval.

    Reads from state:  query (or rewritten_query if set), doctor_id, top_k, document_ids
    Writes to state:   retrieved_chunks, node_timings["retriever"]

    In Week 8, if rewritten_query is set (from QueryRewriterNode), this node
    automatically uses it instead of the original query.
    """
    t0 = time.monotonic()

    from config import get_settings
    from database import AsyncSessionLocal as db_factory
    from rag.hybrid_retriever import HybridRetriever

    settings = get_settings()

    # Query priority: sanitized (PII-masked) > rewritten > original
    # sanitized_query: set by input_sanitizer_node (Week 9)
    # rewritten_query: set by query_rewriter_node (Week 8)
    effective_query = (
        state.get("sanitized_query")
        or state.get("rewritten_query")
        or state["query"]
    )
    doctor_id = state["doctor_id"]
    top_k = state.get("top_k", 5)
    document_ids = state.get("document_ids")

    logger.info(
        "[retriever_node] query=%r doctor=%s top_k=%d",
        effective_query[:60], doctor_id, top_k
    )

    retriever = HybridRetriever.from_settings(settings, db_session_factory=db_factory)

    chunks = await retriever.retrieve(
        query=effective_query,
        doctor_id=doctor_id,
        top_k=top_k,
        document_ids=document_ids,
    )

    # Serialize to plain dicts (JSON-safe for LangGraph state)
    serialized = [
        {
            "chunk_id": c.chunk_id,
            "document_id": c.document_id,
            "filename": c.filename,
            "content": c.content,
            "context": c.context,
            "page_number": c.page_number,
            "section_title": c.section_title,
            "similarity": c.similarity,
            "trust_level": c.trust_level,
        }
        for c in chunks
    ]

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    logger.info(
        "[retriever_node] done: %d chunks in %dms",
        len(serialized), elapsed_ms
    )

    timings = dict(state.get("node_timings", {}))
    timings["retriever"] = elapsed_ms

    return {
        "retrieved_chunks": serialized,
        "node_timings": timings,
    }
