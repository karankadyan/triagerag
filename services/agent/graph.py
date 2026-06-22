"""
Agent Graph — the LangGraph StateGraph wiring all nodes together.

Week 8 Graph:

  START
    │
    ▼
  retriever_node ─────────────────────────────────────────────────────┐
    │                                                                  │
    ▼                                                                  │ (rewriter loop)
  grader_node                                                          │
    │                                                                  │
    ├── "relevant" ──────────────→ output_validator_node ─→ generator_node ─→ END
    │
    └── "not_relevant"
          ├── retry_count < max_retries ──→ query_rewriter_node ───────┘
          └── retry_count >= max_retries → fallback_node ──────────────→ END

Node summary:
  retriever_node       — Hybrid search (vector + BM25 + RRF)
  grader_node          — Similarity threshold relevance check
  query_rewriter_node  — Reformulate query using LLM (llama3.2:3b)
  output_validator_node— Confidence scoring + review_queue write
  generator_node       — Answer generation via LLM
  fallback_node        — Structured "not found" response (no LLM)

Usage:
    from agent.graph import run_agent

    result = await run_agent(query="lisinopril dosing", doctor_id="...")
    print(result["answer"])
    print(result["confidence_score"])
    print(result["flagged_for_review"])
    print(result["node_timings"])
    print(result["trace_id"])

The compiled graph is a singleton — built once at startup, reused per request.
"""
import logging
import sys
import os
from typing import Any, Optional

logger = logging.getLogger(__name__)

# Ensure API package imports work from the agent service
_api_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "api"))
if _api_dir not in sys.path:
    sys.path.insert(0, _api_dir)


def build_graph():
    """
    Compile the Week 8 LangGraph StateGraph.

    The compiled graph is thread-safe and should be created once at startup
    and reused across requests (stateless between invocations).
    """
    from langgraph.graph import StateGraph, END, START

    from agent.state import AgentState
    from agent.nodes.retriever_node import retriever_node
    from agent.nodes.grader_node import grader_node, route_after_grader
    from agent.nodes.query_rewriter_node import query_rewriter_node
    from agent.nodes.output_validator_node import output_validator_node
    from agent.nodes.generator_node import generator_node
    from agent.nodes.fallback_node import fallback_node

    # ── Build ──────────────────────────────────────────────────────────────────
    builder = StateGraph(AgentState)

    # Register all Week 8 nodes
    builder.add_node("retriever_node", retriever_node)
    builder.add_node("grader_node", grader_node)
    builder.add_node("query_rewriter_node", query_rewriter_node)
    builder.add_node("output_validator_node", output_validator_node)
    builder.add_node("generator_node", generator_node)
    builder.add_node("fallback_node", fallback_node)

    # ── Wire edges ─────────────────────────────────────────────────────────────

    # Entry point
    builder.add_edge(START, "retriever_node")

    # Retriever → Grader (always)
    builder.add_edge("retriever_node", "grader_node")

    # Grader → (conditional):
    #   "generator_node" if relevant
    #   "query_rewriter_node" if not_relevant AND retries remain
    #   "__end__" (→ fallback_node) if retries exhausted
    builder.add_conditional_edges(
        "grader_node",
        route_after_grader,
        {
            "generator_node": "output_validator_node",  # relevant → validate first
            "query_rewriter_node": "query_rewriter_node",
            "__end__": "fallback_node",
        },
    )

    # Rewriter → back to Retriever (the retry loop)
    builder.add_edge("query_rewriter_node", "retriever_node")

    # Output validator → Generator (confidence scored, then generate)
    builder.add_edge("output_validator_node", "generator_node")

    # Terminal nodes → END
    builder.add_edge("generator_node", END)
    builder.add_edge("fallback_node", END)

    # ── Compile ────────────────────────────────────────────────────────────────
    compiled = builder.compile()

    logger.info(
        "Agent graph compiled (Week 8): "
        "retriever → grader → [rewriter↺ | validator → generator | fallback] → END"
    )
    return compiled


# Module-level singleton
_graph = None


def get_graph():
    """Return the singleton compiled graph, building it on first call."""
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


def reset_graph():
    """Force graph recompilation on next get_graph() call. Used in tests."""
    global _graph
    _graph = None


async def run_agent(
    query: str,
    doctor_id: str,
    top_k: int = 5,
    document_ids: Optional[list[str]] = None,
    trace_id: Optional[str] = None,
    max_retries: int = 2,
    trace: bool = False,
) -> dict[str, Any]:
    """
    Run the full Week 8 agent graph for a single query.

    Args:
        query:        The user's clinical question.
        doctor_id:    Tenant isolation — scopes retrieval.
        top_k:        Number of chunks to retrieve per pass.
        document_ids: Optional whitelist of document IDs.
        trace_id:     Correlation ID (auto-generated if not provided).
        max_retries:  Max query rewrites before giving up (overridden by doctor.max_retries).
        trace:        If True, emit detailed trace log.

    Returns:
        Final AgentState dict. Key fields:
          answer           — the generated answer (or fallback message)
          confidence_score — float 0.0–1.0
          flagged_for_review — bool
          review_queue_id  — UUID string if flagged, else None
          grader_decision  — "relevant" | "not_relevant"
          retry_count      — number of rewrites performed
          node_timings     — per-node latency dict (ms)
          trace_id         — correlation ID for logs + audit_logs
    """
    from agent.state import initial_state

    state = initial_state(
        query=query,
        doctor_id=doctor_id,
        top_k=top_k,
        document_ids=document_ids,
        trace_id=trace_id,
        max_retries=max_retries,
    )

    graph = get_graph()

    # recursion_limit must cover: retriever + grader + (rewriter + retriever + grader) × max_retries
    # = 3 + 3 × max_retries nodes; set 25 as safe upper bound
    config = {"recursion_limit": 25}

    logger.info(
        "run_agent start: trace_id=%s query=%r doctor_id=%s max_retries=%d",
        state["trace_id"], query[:60], doctor_id, max_retries,
    )

    final_state = await graph.ainvoke(state, config=config)

    if trace:
        logger.info(
            "Agent trace: trace_id=%s retrieved=%d grader=%s rewrites=%d "
            "confidence=%.4f flagged=%s answer_len=%d timings=%s",
            final_state.get("trace_id"),
            len(final_state.get("retrieved_chunks", [])),
            final_state.get("grader_decision"),
            final_state.get("retry_count", 0),
            final_state.get("confidence_score", 0.0),
            final_state.get("flagged_for_review"),
            len(final_state.get("answer", "")),
            final_state.get("node_timings"),
        )

    return final_state
