"""
Agent Graph — the LangGraph StateGraph wiring all nodes together.

Week 8 Graph (updated from Week 7):

  START
    │
    ▼
  retriever_node  ──→  retrieved_chunks populated
    │
    ▼
  grader_node     ──→  grader_decision: "relevant" | "not_relevant"
    │
    ├── "relevant"     ──→  generator_node  ──→  END
    │
    └── "not_relevant" ──→  fallback_node   ──→  END
                             ↑ Week 8: query_rewriter_node checks retry_count first

Changes from Week 7:
  - fallback_node wired in (not_relevant → fallback → END instead of naked END)
  - trace_id threaded through run_agent for correlation (Issue 21)
  - graph_version = "week8"

Usage:
    from agent.graph import build_graph, run_agent

    result = await run_agent(query="lisinopril dosing", doctor_id="...")
    print(result["answer"])
    print(result["node_timings"])
    print(result["trace_id"])   # Use this to correlate with logs/audit_logs

The graph is compiled once and reused across requests.
"""
import logging
import sys
import os
from typing import Any, Optional

logger = logging.getLogger(__name__)

# Ensure API package imports work
_api_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "api"))
if _api_dir not in sys.path:
    sys.path.insert(0, _api_dir)


def build_graph():
    """
    Compile the LangGraph StateGraph.

    Returns a compiled graph (CompiledStateGraph) that can be invoked
    with ainvoke() or invoked synchronously with invoke().\n
    The compiled graph is thread-safe and should be created once at startup
    and reused across requests (it's stateless between invocations).
    """
    from langgraph.graph import StateGraph, END, START

    from agent.state import AgentState
    from agent.nodes.retriever_node import retriever_node
    from agent.nodes.grader_node import grader_node, route_after_grader
    from agent.nodes.generator_node import generator_node
    from agent.nodes.fallback_node import fallback_node

    # ── Build the graph ────────────────────────────────────────────────────────
    builder = StateGraph(AgentState)

    # Register nodes
    builder.add_node("retriever_node", retriever_node)
    builder.add_node("grader_node", grader_node)
    builder.add_node("generator_node", generator_node)
    builder.add_node("fallback_node", fallback_node)

    # ── Wire edges ─────────────────────────────────────────────────────────────
    # Entry point
    builder.add_edge(START, "retriever_node")

    # Retriever → Grader (always)
    builder.add_edge("retriever_node", "grader_node")

    # Grader → (conditional) Generator or Fallback
    builder.add_conditional_edges(
        "grader_node",
        route_after_grader,
        {
            "generator_node": "generator_node",
            # Week 7 went to __end__ directly; Week 8 routes to fallback first
            "__end__": "fallback_node",
        },
    )

    # Both terminal nodes → END
    builder.add_edge("generator_node", END)
    builder.add_edge("fallback_node", END)

    # ── Compile ────────────────────────────────────────────────────────────────
    compiled = builder.compile()

    logger.info(
        "Agent graph compiled (Week 8): "
        "START → retriever → grader → [generator → END | fallback → END]"
    )
    return compiled


# Module-level singleton — compiled once, reused per request
_graph = None


def get_graph():
    """Return the singleton compiled graph, building it on first call."""
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


async def run_agent(
    query: str,
    doctor_id: str,
    top_k: int = 5,
    document_ids: Optional[list[str]] = None,
    trace_id: Optional[str] = None,
    trace: bool = False,
) -> dict[str, Any]:
    """
    Run the full agent graph for a single query.

    Args:
        query:        The user's clinical question.
        doctor_id:    Tenant isolation — scopes retrieval.
        top_k:        Number of chunks to retrieve.
        document_ids: Optional whitelist of document IDs.
        trace_id:     Correlation ID (generated if not provided). Store in audit_logs.
        trace:        If True, log step-by-step node transitions.

    Returns:
        The final AgentState dict with answer, sources, node_timings, trace_id, etc.
    """
    from agent.state import initial_state

    state = initial_state(
        query=query,
        doctor_id=doctor_id,
        top_k=top_k,
        document_ids=document_ids,
        trace_id=trace_id,
    )

    graph = get_graph()

    config = {"recursion_limit": 25}  # Week 8 retry loops need higher limit

    logger.info(
        "run_agent start: trace_id=%s query=%r doctor_id=%s",
        state["trace_id"], query[:60], doctor_id
    )

    # Run the graph asynchronously
    final_state = await graph.ainvoke(state, config=config)

    if trace:
        logger.info(
            "Agent trace: trace_id=%s retrieved=%d grader=%s answer_len=%d timings=%s",
            final_state.get("trace_id"),
            len(final_state.get("retrieved_chunks", [])),
            final_state.get("grader_decision"),
            len(final_state.get("answer", "")),
            final_state.get("node_timings"),
        )

    return final_state
