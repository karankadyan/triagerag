"""
Fallback Node — returns a structured "no answer" response when the grader
determines the knowledge base has nothing relevant to the query.

Why this node exists (upgrade.md Issue 19):
  Before this node, grader_decision=not_relevant caused the graph to route
  to END with state.answer="" — an empty string silently propagating up to
  the API and eventually back to the patient as "No answer generated."

  This node gives the patient a clear, friendly explanation and preserves
  a consistent response format regardless of the graph path taken. It also
  makes the state explicit for Week 8's query_rewriter_node: if
  grader_decision=not_relevant AND retry_count >= max_retries, the fallback
  fires. The rewriter checks `retry_count` before deciding whether to retry
  or fallback.

Graph position (Week 7/8):
  grader_node
    ├─ "relevant" → generator_node → END
    └─ "not_relevant" → fallback_node → END
                         ↑ (Week 8: first checks retry_count, may loop back)
"""
import logging
import time
from typing import Any

logger = logging.getLogger(__name__)

# ── Fallback response template ────────────────────────────────────────────────

FALLBACK_ANSWER = (
    "I wasn't able to find relevant information in the available medical "
    "reference materials to answer your question.\n\n"
    "This could mean:\n"
    "• The topic isn't covered in the uploaded documents\n"
    "• The question may need to be rephrased differently\n"
    "• Additional reference materials may need to be added\n\n"
    "Please consult your doctor directly or refer to up-to-date medical guidelines "
    "for information on this topic. If this is urgent or an emergency, "
    "please contact emergency services immediately."
)


def fallback_node(state: dict[str, Any]) -> dict[str, Any]:
    """
    Write a structured fallback answer when the grader finds no relevant chunks.

    This node DOES NOT call the LLM — it returns a deterministic template.
    This is intentional: if the retriever found nothing relevant, hallucinating
    an answer via LLM would be worse than a transparent "I don't know."

    Returns a partial state update dict.
    """
    t0 = time.monotonic()
    trace_id = state.get("trace_id", "")
    query = state.get("query", "")
    retry_count = state.get("retry_count", 0)

    logger.info(
        "fallback_node: trace_id=%s query=%r grader_decision=%s retry_count=%d",
        trace_id, query[:60], state.get("grader_decision"), retry_count
    )

    elapsed_ms = int((time.monotonic() - t0) * 1000)

    return {
        "answer": FALLBACK_ANSWER,
        "had_context": False,
        "sources": [],
        "node_timings": {
            **state.get("node_timings", {}),
            "fallback": elapsed_ms,
        },
    }
