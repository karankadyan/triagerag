"""
Agent Graph — the LangGraph StateGraph wiring all nodes together.

Week 9 Graph:

  START
    │
    ▼
  safety_node ─── emergency_detected=True ──────────────────────────────→ END
    │
    │ (CLEAR)
    ▼
  input_sanitizer_node
    │
    ▼
  retriever_node ──────────────────────────────────────────────────────┐
    │                                                                   │ (rewriter loop)
    ▼                                                                   │
  grader_node                                                           │
    │                                                                   │
    ├── "relevant" ────→ output_validator_node ─→ generator_node ─→ disclaimer_appender_node ─→ END
    │
    └── "not_relevant"
          ├── retry_count < max_retries ──→ query_rewriter_node ────────┘
          └── retry_count >= max_retries → fallback_node ───────────────→ END

Node summary:
  safety_node            — Two-tier emergency detection (regex + LLM)
  input_sanitizer_node   — PII masking (presidio)
  retriever_node         — Hybrid search (vector + BM25 + RRF)
  grader_node            — Similarity threshold relevance check
  query_rewriter_node    — Reformulate query using LLM (llama3.2:3b)
  output_validator_node  — Confidence scoring + review_queue write
  generator_node         — Answer generation via LLM
  disclaimer_appender_node — Append doctor's medical disclaimer
  fallback_node          — Structured "not found" response (no LLM)

Usage:
    from agent.graph import run_agent

    result = await run_agent(query="lisinopril dosing", doctor_id="...")
    print(result["answer"])
    print(result["emergency_detected"])
    print(result["pii_found"])
    print(result["confidence_score"])
    print(result["node_timings"])
    print(result["trace_id"])
"""
import logging
import sys
import os
from typing import Any, Optional

logger = logging.getLogger(__name__)

_api_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "api"))
if _api_dir not in sys.path:
    sys.path.insert(0, _api_dir)


def build_graph():
    """
    Compile the Week 9 LangGraph StateGraph.

    The compiled graph is thread-safe and should be created once at startup
    and reused across requests (stateless between invocations).
    """
    from langgraph.graph import StateGraph, END, START

    from agent.state import AgentState
    from agent.nodes.safety_node import safety_node, route_after_safety
    from agent.nodes.input_sanitizer_node import input_sanitizer_node
    from agent.nodes.retriever_node import retriever_node
    from agent.nodes.grader_node import grader_node, route_after_grader
    from agent.nodes.query_rewriter_node import query_rewriter_node
    from agent.nodes.output_validator_node import output_validator_node
    from agent.nodes.generator_node import generator_node
    from agent.nodes.disclaimer_appender_node import disclaimer_appender_node
    from agent.nodes.fallback_node import fallback_node

    builder = StateGraph(AgentState)

    # ── Register all Week 9 nodes ──────────────────────────────────────────────
    builder.add_node("safety_node", safety_node)
    builder.add_node("input_sanitizer_node", input_sanitizer_node)
    builder.add_node("retriever_node", retriever_node)
    builder.add_node("grader_node", grader_node)
    builder.add_node("query_rewriter_node", query_rewriter_node)
    builder.add_node("output_validator_node", output_validator_node)
    builder.add_node("generator_node", generator_node)
    builder.add_node("disclaimer_appender_node", disclaimer_appender_node)
    builder.add_node("fallback_node", fallback_node)

    # ── Wire edges ─────────────────────────────────────────────────────────────

    # Entry: every query goes through safety first
    builder.add_edge(START, "safety_node")

    # Safety → (conditional):
    #   "__end__" if emergency detected (routes to fallback for consistent answer field)
    #   "input_sanitizer_node" if clear
    builder.add_conditional_edges(
        "safety_node",
        route_after_safety,
        {
            "__end__": END,                        # Emergency: exit immediately
            "input_sanitizer_node": "input_sanitizer_node",
        },
    )

    # Sanitizer → Retriever (always)
    builder.add_edge("input_sanitizer_node", "retriever_node")

    # Retriever → Grader (always)
    builder.add_edge("retriever_node", "grader_node")

    # Grader → (conditional):
    #   "generator_node" if relevant → routes to output_validator first
    #   "query_rewriter_node" if not_relevant AND retries remain
    #   "__end__" (→ fallback_node) if retries exhausted
    builder.add_conditional_edges(
        "grader_node",
        route_after_grader,
        {
            "generator_node": "output_validator_node",   # relevant → validate first
            "query_rewriter_node": "query_rewriter_node",
            "__end__": "fallback_node",
        },
    )

    # Rewriter → back to Retriever (retry loop)
    builder.add_edge("query_rewriter_node", "retriever_node")

    # Output validator → Generator → Disclaimer
    builder.add_edge("output_validator_node", "generator_node")
    builder.add_edge("generator_node", "disclaimer_appender_node")

    # Terminal nodes → END
    builder.add_edge("disclaimer_appender_node", END)
    builder.add_edge("fallback_node", END)

    compiled = builder.compile()

    logger.info(
        "Agent graph compiled (Week 9): "
        "safety → sanitizer → retriever → grader → "
        "[rewriter↺ | validator → generator → disclaimer | fallback] → END"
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
    Run the full Week 9 agent graph for a single query.

    Returns:
        Final AgentState dict. Key fields:
          answer              — generated answer, emergency response, or fallback
          emergency_detected  — bool: True if query was an emergency
          emergency_type      — "cardiac" | "stroke" | "mental_health" | etc.
          pii_found           — bool: True if PII was detected and masked
          pii_types           — list of entity types found (PERSON, PHONE...)
          confidence_score    — float 0.0–1.0
          flagged_for_review  — bool
          grader_decision     — "relevant" | "not_relevant"
          retry_count         — number of rewrites performed
          node_timings        — per-node latency dict (ms)
          trace_id            — correlation ID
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

    # recursion_limit: safety(1) + sanitizer(1) + retriever(1) + grader(1) +
    #   (rewriter + retriever + grader) × max_retries + validator(1) + gen(1) + disclaimer(1) + fallback(1)
    config = {"recursion_limit": 30}

    logger.info(
        "run_agent start: trace_id=%s query=%r doctor_id=%s",
        state["trace_id"], query[:60], doctor_id,
    )

    final_state = await graph.ainvoke(state, config=config)

    if trace:
        logger.info(
            "Agent trace: trace_id=%s emergency=%s pii=%s grader=%s "
            "rewrites=%d confidence=%.4f flagged=%s timings=%s",
            final_state.get("trace_id"),
            final_state.get("emergency_detected"),
            final_state.get("pii_found"),
            final_state.get("grader_decision"),
            final_state.get("retry_count", 0),
            final_state.get("confidence_score", 0.0),
            final_state.get("flagged_for_review"),
            final_state.get("node_timings"),
        )

    return final_state


# ── Week 14: SSE Streaming ────────────────────────────────────────────────────

# Human-readable labels for each graph node shown in the UI progress bar
_NODE_LABELS: dict[str, str] = {
    "safety_node":             "Checking safety...",
    "input_sanitizer_node":    "Processing query...",
    "retriever_node":          "Searching knowledge base...",
    "grader_node":             "Grading results...",
    "query_rewriter_node":     "Refining query...",
    "output_validator_node":   "Validating confidence...",
    "generator_node":          "Generating answer...",
    "disclaimer_appender_node":"Adding disclaimer...",
    "fallback_node":           "Preparing fallback response...",
}


async def run_agent_stream(
    query: str,
    doctor_id: str,
    top_k: int = 5,
    document_ids: Optional[list[str]] = None,
    trace_id: Optional[str] = None,
    max_retries: int = 2,
):
    """
    Async generator that yields SSE-ready dicts for the streaming chat endpoint.

    Event types emitted in order:
      1. {"type": "start",    "trace_id": "...", "query": "..."}
      2. {"type": "node",     "node": "retriever_node", "label": "Searching...", "seq": 1}
         (one event per node as it completes)
      3. {"type": "token",    "token": "partial answer text..."}
         (streamed tokens from generator_node, if LLM supports streaming)
      4. {"type": "done",     "answer": "...", "sources": [...], ...full final state fields}
      5. {"type": "error",    "message": "..."} — only if something goes wrong

    The consumer (patient portal) renders:
      - Step 2 as an animated "Searching knowledge base..." progress bar
      - Step 3 as character-by-character text appearing in the chat bubble
      - Step 4 fills in confidence badge, sources accordion, latency
    """
    import json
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
    config = {"recursion_limit": 30}
    actual_trace_id = state["trace_id"]

    logger.info(
        "run_agent_stream start: trace_id=%s query=%r doctor_id=%s",
        actual_trace_id, query[:60], doctor_id,
    )

    # ── 1. Start event ────────────────────────────────────────────────────────
    yield json.dumps({
        "type": "start",
        "trace_id": actual_trace_id,
        "query": query,
    })

    node_seq = 0
    final_state: Optional[dict[str, Any]] = None

    try:
        # ── 2. Stream graph events using astream_events ───────────────────────
        # Version "v2" gives richer metadata including node names
        async for event in graph.astream_events(state, config=config, version="v2"):
            kind = event.get("event", "")
            name = event.get("name", "")

            # Node completed — emit progress event
            if kind == "on_chain_end" and name in _NODE_LABELS:
                node_seq += 1
                yield json.dumps({
                    "type": "node",
                    "node": name,
                    "label": _NODE_LABELS[name],
                    "seq": node_seq,
                })

            # LLM token streaming from generator node
            elif kind == "on_chat_model_stream":
                chunk = event.get("data", {}).get("chunk")
                if chunk:
                    token_text = ""
                    if hasattr(chunk, "content"):
                        token_text = chunk.content
                    elif isinstance(chunk, str):
                        token_text = chunk
                    if token_text:
                        yield json.dumps({
                            "type": "token",
                            "token": token_text,
                        })

            # Capture final graph output
            elif kind == "on_chain_end" and name == "LangGraph":
                output = event.get("data", {}).get("output")
                if isinstance(output, dict):
                    final_state = output

        # ── 3. Fallback: if astream_events didn't capture final state, invoke ──
        if final_state is None:
            final_state = await graph.ainvoke(state, config=config)

        # ── 4. Done event with full response ──────────────────────────────────
        conf = final_state.get("confidence_score", 0.0)
        if conf >= 0.7:
            confidence_level = "high"
        elif conf >= 0.4:
            confidence_level = "medium"
        else:
            confidence_level = "low"

        yield json.dumps({
            "type": "done",
            "trace_id": final_state.get("trace_id", actual_trace_id),
            "answer": final_state.get("answer", "No answer generated."),
            "sources": final_state.get("sources", []),
            "model": final_state.get("model", "unknown"),
            "grader_decision": final_state.get("grader_decision", "pending"),
            "grader_reasoning": final_state.get("grader_reasoning", ""),
            "retry_count": final_state.get("retry_count", 0),
            "node_timings": final_state.get("node_timings", {}),
            "confidence_score": conf,
            "confidence_level": confidence_level,
            "flagged_for_review": final_state.get("flagged_for_review", False),
            "review_queue_id": final_state.get("review_queue_id"),
            "emergency_detected": final_state.get("emergency_detected", False),
            "emergency_type": final_state.get("emergency_type", ""),
            "pii_found": final_state.get("pii_found", False),
            "had_context": final_state.get("had_context", False),
            "chunks_retrieved": len(final_state.get("retrieved_chunks", [])),
        })

    except Exception as exc:
        logger.error("run_agent_stream error: trace_id=%s %s", actual_trace_id, exc, exc_info=True)
        yield json.dumps({
            "type": "error",
            "message": f"Agent error: {exc}",
            "trace_id": actual_trace_id,
        })
