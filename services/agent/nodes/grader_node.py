"""
GraderNode — evaluates whether retrieved chunks are relevant to the query.

This is the "self-awareness" feature of the agentic system.
Without a grader, the LLM receives irrelevant context and either hallucinates
or produces a confused answer. The grader acts as a relevance filter.

Grading strategy (two-tier):
  1. Similarity threshold (primary): chunks with similarity < SIMILARITY_THRESHOLD
     are filtered out immediately — fast and reliable on any model size.
  2. Keyword overlap check (secondary): if similarity is borderline, check that
     the chunk shares at least one meaningful term with the query.

Why NOT use LLM grading on llama3.2:3b?
  LLM-based binary classifiers work well on GPT-4 / Claude class models which
  reliably follow "Answer YES or NO only" instructions.
  llama3.2:3b does not reliably produce single-word outputs — it often generates
  a full sentence (like "No, this chunk is not relevant...") which our parser
  sees as starting with "NO" and marks as not_relevant even for relevant content.
  This is a fundamental limitation of small models for instruction-following.

  In production (Week 9+): if the doctor configures an OpenAI API key, we swap
  in GPT-4o-mini which does LLM grading reliably and cheaply (~$0.0001/query).
  Until then, the similarity threshold approach is more reliable.

Output routing (used in graph.py):
  - "relevant"     → generator_node
  - "not_relevant" → END (Week 8: → query_rewriter_node)
"""
import logging
import sys
import os
import time
from typing import Any

logger = logging.getLogger(__name__)

_api_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "api"))
if _api_dir not in sys.path:
    sys.path.insert(0, _api_dir)

# ── Tuning parameters ─────────────────────────────────────────────────────────

# In our hybrid retriever, the similarity field in state holds the RRF score.
# RRF scores are NOT cosine similarities — they are rank-based scores.
# Typical RRF score range: 0.008 - 0.020 (higher = more relevant).
# A score near 0.008 means rank ~120 (very irrelevant).
# A score near 0.020 means rank ~1 in multiple lists (very relevant).
#
# MIN_BEST_SIMILARITY = 0.008 → the knowledge base must have at least ONE
# result that ranked in the top ~120 for either vector or BM25.
# Anything below this means the document corpus has nothing related.
SIMILARITY_THRESHOLD = 0.0    # Pass individual chunks (relies on MIN_BEST instead)
MIN_RELEVANT_CHUNKS = 1       # At least 1 chunk must pass to proceed
MIN_BEST_SIMILARITY = 0.008   # Below this = corpus has nothing related to query


def _grade_chunk_by_similarity(chunk: dict, min_similarity: float) -> bool:
    """
    Grade a chunk based on its similarity score.
    This is fast (<1ms), reliable, and scales perfectly to any model.
    """
    sim = chunk.get("similarity", 0.0)
    return sim >= min_similarity


def _keyword_overlap(query: str, content: str, min_overlap: int = 1) -> bool:
    """
    Check if the chunk shares at least min_overlap meaningful tokens with the query.
    Used as a secondary filter for borderline cases.
    """
    from rag.bm25_retriever import medical_tokenize
    query_tokens = set(medical_tokenize(query.lower()))
    content_tokens = set(medical_tokenize(content[:300].lower()))
    common = query_tokens & content_tokens
    return len(common) >= min_overlap


async def grader_node(state: dict) -> dict[str, Any]:
    """
    LangGraph node: relevance grading via similarity threshold + keyword overlap.

    Reads from state:  query, retrieved_chunks
    Writes to state:   grader_decision, grader_reasoning, chunks_relevant_count,
                       node_timings["grader"]

    Routing:
      Returns grader_decision = "relevant" or "not_relevant"
      The graph uses this to decide: generator vs END (or rewrite in Week 8).
    """
    t0 = time.monotonic()

    chunks = state.get("retrieved_chunks", [])
    query = state["query"]

    logger.info("[grader_node] grading %d chunks for query=%r", len(chunks), query[:50])

    # ── No chunks at all ──────────────────────────────────────────────────────
    if not chunks:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        timings = dict(state.get("node_timings", {}))
        timings["grader"] = elapsed_ms
        return {
            "grader_decision": "not_relevant",
            "grader_reasoning": "No chunks retrieved — knowledge base may be empty.",
            "chunks_relevant_count": 0,
            "node_timings": timings,
        }

    # ── Check if best chunk meets minimum quality bar ─────────────────────────
    best_sim = max(c.get("similarity", 0.0) for c in chunks)
    if best_sim < MIN_BEST_SIMILARITY:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        timings = dict(state.get("node_timings", {}))
        timings["grader"] = elapsed_ms
        reasoning = (
            f"Best chunk similarity ({best_sim:.4f}) is below minimum "
            f"threshold ({MIN_BEST_SIMILARITY}). Knowledge base likely has no "
            f"relevant content for this query."
        )
        logger.info("[grader_node] best_sim=%.4f < threshold — not_relevant", best_sim)
        return {
            "grader_decision": "not_relevant",
            "grader_reasoning": reasoning,
            "chunks_relevant_count": 0,
            "node_timings": timings,
        }

    # ── Grade each chunk ──────────────────────────────────────────────────────
    chunk_grades = []
    for i, chunk in enumerate(chunks[:5]):  # Grade top 5 max
        passes_sim = _grade_chunk_by_similarity(chunk, SIMILARITY_THRESHOLD)
        passes_kw = _keyword_overlap(query, chunk.get("content", ""))
        # Pass if either condition holds (OR — generous grading for small models)
        is_relevant = passes_sim or passes_kw
        chunk_grades.append((chunk, is_relevant))

        logger.debug(
            "[grader_node] chunk %d p.%s sim=%.4f sim_pass=%s kw_pass=%s → %s",
            i + 1,
            chunk.get("page_number", "?"),
            chunk.get("similarity", 0),
            passes_sim, passes_kw,
            "✓" if is_relevant else "✗"
        )

    relevant_count = sum(1 for _, r in chunk_grades if r)
    decision = "relevant" if relevant_count >= MIN_RELEVANT_CHUNKS else "not_relevant"

    grade_lines = [
        f"  Chunk {i+1} (p.{c.get('page_number','?')}, sim={c.get('similarity',0):.4f}): "
        f"{'✓ relevant' if r else '✗ not relevant'}"
        for i, (c, r) in enumerate(chunk_grades)
    ]
    reasoning = (
        f"Graded {len(chunk_grades)} chunks: {relevant_count}/{len(chunk_grades)} relevant "
        f"(best_sim={best_sim:.4f}, threshold={SIMILARITY_THRESHOLD}).\n"
        + "\n".join(grade_lines)
    )

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    logger.info(
        "[grader_node] decision=%s relevant=%d/%d best_sim=%.4f in %dms",
        decision, relevant_count, len(chunk_grades), best_sim, elapsed_ms
    )

    timings = dict(state.get("node_timings", {}))
    timings["grader"] = elapsed_ms

    return {
        "grader_decision": decision,
        "grader_reasoning": reasoning,
        "chunks_relevant_count": relevant_count,
        "node_timings": timings,
    }


def route_after_grader(state: dict) -> str:
    """
    Conditional edge function used in graph.py.
    Returns the name of the next node based on grader_decision.

    Week 7: relevant → generator, not_relevant → END (via fallback_node)
    Week 8: not_relevant → query_rewriter (if retry_count < max_retries)
            not_relevant → fallback_node  (if retries exhausted)
    """
    decision = state.get("grader_decision", "not_relevant")

    if decision == "relevant":
        return "generator_node"

    # Not relevant — check if we have retries left
    retry_count = state.get("retry_count", 0)
    max_retries = state.get("max_retries", 2)

    if retry_count < max_retries:
        logger.info(
            "[grader_node] routing to rewriter (retry %d/%d)",
            retry_count + 1, max_retries,
        )
        return "query_rewriter_node"

    logger.info(
        "[grader_node] retries exhausted (%d/%d) → fallback",
        retry_count, max_retries,
    )
    return "__end__"
