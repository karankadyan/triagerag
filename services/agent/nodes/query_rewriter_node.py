"""
QueryRewriterNode — reformulates the user's query when retrieval fails.

Why query rewriting?
  When the grader decides "not_relevant", it can mean two things:
    A) The knowledge base genuinely doesn't have the answer (give up)
    B) The query was phrased in a way that didn't match the indexed content

  A patient asking "my chest gets tight on exercise" may fail retrieval, but
  "exercise-induced angina symptoms" would succeed. The rewriter bridges this gap.

Rewriting strategy:
  1. Prompt llama3.2:3b to generate an alternative phrasing of the query
     using medical terminology / expanding acronyms / switching perspective
  2. The rewritten query is stored in state.rewritten_query
  3. retriever_node already reads rewritten_query first (implemented in Week 7)
  4. If retry_count >= max_retries, graph routes to fallback_node (not here)

Why we still use llama3.2:3b despite its limitations:
  Query rewriting is an INSTRUCTION task, not a CLASSIFICATION task.
  "Rephrase this question" is more lenient than "answer YES or NO only."
  The model produces a valid alternative phrasing even if the instruction
  isn't followed perfectly — any rephrasing is useful.

Prompt design:
  - Few-shot examples guide the model toward medically precise rewrites
  - System prompt is short (model is small, context is precious)
  - We extract only the first non-empty line of the output (robust parser)

Graph position (Week 8):
  grader_node (not_relevant, retry_count < max_retries)
    → query_rewriter_node
      → retriever_node  (uses new rewritten_query)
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

# ── Prompt templates ──────────────────────────────────────────────────────────

_SYSTEM = (
    "You are a medical query reformulation assistant. "
    "Your job is to rephrase a patient's health question using precise medical "
    "terminology so it better matches clinical reference documents. "
    "Return ONLY the rephrased question. No explanation. No preamble."
)

_FEW_SHOT = """Examples:
Patient: "my chest gets tight when I walk fast"
Rephrased: "exercise-induced angina or exertional chest pain symptoms"

Patient: "I keep forgetting things and feel confused"
Rephrased: "cognitive impairment memory loss differential diagnosis"

Patient: "blood pressure pill side effects"
Rephrased: "antihypertensive medication adverse effects ACE inhibitor beta blocker"

Patient: "my sugar is always high even with insulin"
Rephrased: "insulin resistance type 2 diabetes hyperglycemia management"

Patient: "what foods to avoid with my heart condition"
Rephrased: "dietary recommendations cardiovascular disease sodium restriction"
"""


def _build_rewrite_prompt(original_query: str, previous_rewrites: list[str]) -> str:
    """Build the user message for the rewriter."""
    history_note = ""
    if previous_rewrites:
        history_note = (
            f"\nPrevious reformulations that did not retrieve relevant results:\n"
            + "\n".join(f"  - {q}" for q in previous_rewrites)
            + "\nGenerate a DIFFERENT rephrasing that avoids those terms.\n"
        )

    return (
        f"{_FEW_SHOT}"
        f"{history_note}"
        f'\nNow rephrase this patient query:\nPatient: "{original_query}"\nRephrased:'
    )


def _extract_rewritten_query(raw_output: str, fallback: str) -> str:
    """
    Extract the first non-empty line from the model output.
    Strips common prefixes the model might add (e.g., "Rephrased:", quotes).
    """
    lines = [line.strip() for line in raw_output.strip().splitlines() if line.strip()]
    if not lines:
        return fallback

    result = lines[0]

    # Strip common prefixes
    for prefix in ("Rephrased:", "Answer:", "Query:", '"', "'"):
        if result.startswith(prefix):
            result = result[len(prefix):].strip()
    for suffix in ('"', "'"):
        if result.endswith(suffix):
            result = result[:-1].strip()

    # If the model returned something very long (paragraph), truncate to first sentence
    if len(result) > 200:
        result = result[:200].rsplit(" ", 1)[0]

    return result or fallback


# ── Node ──────────────────────────────────────────────────────────────────────

async def query_rewriter_node(state: dict) -> dict[str, Any]:
    """
    LangGraph node: query reformulation.

    Reads from state:  query, rewritten_query, rewrite_history, retry_count, trace_id
    Writes to state:   rewritten_query, rewrite_history, retry_count, node_timings["rewriter"]

    The retriever_node already reads state.rewritten_query on the next pass,
    so no other changes are needed in that node.
    """
    t0 = time.monotonic()

    original_query = state["query"]
    previous_rewrites = list(state.get("rewrite_history", []))
    retry_count = state.get("retry_count", 0)
    trace_id = state.get("trace_id", "")

    # Use the latest rewritten query as the "current" query to rephrase further
    current_query = state.get("rewritten_query") or original_query

    logger.info(
        "[query_rewriter] trace_id=%s retry=%d current=%r",
        trace_id, retry_count, current_query[:60],
    )

    from config import get_settings
    import httpx

    settings = get_settings()
    rewritten = current_query  # fallback: use same query if model fails

    try:
        user_prompt = _build_rewrite_prompt(original_query, previous_rewrites)

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{settings.ollama_base_url}/api/generate",
                json={
                    "model": settings.ollama_chat_model,
                    "system": _SYSTEM,
                    "prompt": user_prompt,
                    "stream": False,
                    "options": {
                        "temperature": 0.6,   # Some creativity for varied rewrites
                        "num_predict": 60,    # Short output: just the rephrased query
                        "top_p": 0.9,
                    },
                },
            )
            resp.raise_for_status()
            raw_output = resp.json().get("response", "")

        rewritten = _extract_rewritten_query(raw_output, fallback=current_query)

        logger.info(
            "[query_rewriter] trace_id=%s retry=%d original=%r → rewritten=%r",
            trace_id, retry_count, original_query[:50], rewritten[:60],
        )

    except Exception as e:
        logger.warning(
            "[query_rewriter] trace_id=%s LLM call failed: %s — keeping original query",
            trace_id, e,
        )
        # On failure: keep current query unchanged, increment retry to avoid infinite loop

    # Update rewrite history (append the new rewrite, not the original)
    new_history = previous_rewrites + [rewritten]

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    timings = dict(state.get("node_timings", {}))
    timings[f"rewriter_{retry_count + 1}"] = elapsed_ms

    logger.info("[query_rewriter] done in %dms", elapsed_ms)

    return {
        "rewritten_query": rewritten,
        "rewrite_history": new_history,
        "retry_count": retry_count + 1,
        "node_timings": timings,
    }
