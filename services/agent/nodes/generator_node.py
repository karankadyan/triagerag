"""
GeneratorNode — the final generation step in the agent graph.

Responsibilities:
  1. Build a grounded RAG prompt from the retrieved (and graded) chunks
  2. Call the local LLM (llama3.2:3b) to generate the answer
  3. Format sources for the API response
  4. Return state updates: answer, sources, had_context, model, node_timings

Key differences from the Week 5 Generator:
  - Receives pre-graded chunks (only relevant ones reach this node)
  - Works with plain dicts from state, not RetrievedChunk objects
  - Populates sources list with page/section metadata for citations
  - Updates model field so the response identifies which LLM was used

In Week 8, this node will also compute a confidence score that feeds
the OutputValidatorNode for review queue routing.
"""
import asyncio
import logging
import sys
import os
import time
from typing import Any

logger = logging.getLogger(__name__)

_api_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "api"))
if _api_dir not in sys.path:
    sys.path.insert(0, _api_dir)

NOT_FOUND_ANSWER = (
    "I don't have information about this in the current knowledge base. "
    "The retrieved documents don't appear to contain relevant information "
    "to answer your question. Please consult standard clinical references "
    "or a specialist for this query."
)


async def generator_node(state: dict) -> dict[str, Any]:
    """
    LangGraph node: answer generation.

    Reads from state:  query, retrieved_chunks, grader_decision
    Writes to state:   answer, had_context, sources, model, node_timings["generator"]

    Note: this node is only reached if grader_decision == "relevant".
    If grader routes to __end__ (not_relevant), this node is skipped and
    the final state will have answer="" and had_context=False.
    """
    t0 = time.monotonic()

    query = state["query"]
    chunks = state.get("retrieved_chunks", [])
    grader_decision = state.get("grader_decision", "not_relevant")

    logger.info(
        "[generator_node] generating for query=%r with %d chunks",
        query[:60], len(chunks)
    )

    # Safety check: if somehow called with no relevant context
    if not chunks or grader_decision == "not_relevant":
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        timings = dict(state.get("node_timings", {}))
        timings["generator"] = elapsed_ms
        return {
            "answer": NOT_FOUND_ANSWER,
            "had_context": False,
            "sources": [],
            "model": "",
            "node_timings": timings,
        }

    from config import get_settings
    from rag.prompt_builder import build_prompt
    from rag.generator import Generator
    from rag.retriever import RetrievedChunk

    settings = get_settings()

    # Reconstruct RetrievedChunk objects from state dicts
    # (prompt_builder expects them for the citation() method)
    chunk_objects = [
        RetrievedChunk(
            chunk_id=c["chunk_id"],
            document_id=c["document_id"],
            filename=c["filename"],
            content=c["content"],
            context=c.get("context"),
            page_number=c.get("page_number"),
            section_title=c.get("section_title"),
            similarity=c.get("similarity", 0.0),
            trust_level=c.get("trust_level", "standard"),
        )
        for c in chunks
    ]

    # Build the grounded prompt
    prompt = build_prompt(
        query=query,
        chunks=chunk_objects,
        disclaimer=None,  # Week 10: load from Doctor.disclaimer
    )

    # Generate the answer
    generator = Generator.from_settings(settings)
    result = await generator.generate(
        system_prompt=prompt.system,
        user_prompt=prompt.user,
        chunks_used=prompt.chunks_used,
        had_context=prompt.has_context,
    )

    # Build sources list for API response
    sources = [
        {
            "chunk_id": c["chunk_id"],
            "filename": c["filename"],
            "page_number": c.get("page_number"),
            "section_title": c.get("section_title"),
            "similarity": c.get("similarity", 0.0),
            "preview": c["content"][:200] + ("..." if len(c["content"]) > 200 else ""),
        }
        for c in chunks[:prompt.chunks_used]
    ]

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    timings = dict(state.get("node_timings", {}))
    timings["generator"] = elapsed_ms

    logger.info(
        "[generator_node] done: %d chars in %dms (model=%s)",
        len(result.answer), elapsed_ms, result.model
    )

    return {
        "answer": result.answer,
        "had_context": result.had_context,
        "sources": sources,
        "model": result.model,
        "node_timings": timings,
    }
