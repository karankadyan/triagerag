"""
SafetyNode — medical emergency detector.

This is the FIRST node in the graph. Every query passes through here before
any retrieval or generation happens.

Week 17: Refactored to import regex patterns, LLM prompts, and few-shot
examples from emergency_keywords.py so they can be independently tested
and maintained. Logic is unchanged.

Design (upgrade.md Issue 7):
  Two-tier detection:

  Tier 1 — Regex fast-path (< 1ms, no LLM):
    Scans for explicit high-confidence emergency keywords.
    If matched → immediately return emergency template.

  Tier 2 — LLM classifier (llama3.2:3b, ~1-3s):
    For all other queries. Falls back to CLEAR on any error.
    Retries once on malformed output.

  Secondary categorisation (Week 17):
    When LLM detects an emergency but gives no category type,
    a keyword scan picks the most specific template.

Output routing:
  emergency_detected = True  → END immediately with emergency response
  emergency_detected = False → next node (input_sanitizer_node)
"""
import json
import logging
import os
import sys
import time
from typing import Any

logger = logging.getLogger(__name__)

_api_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "api"))
if _api_dir not in sys.path:
    sys.path.insert(0, _api_dir)

# Week 17: import all constants from dedicated module
from nodes.emergency_keywords import (
    LLM_SYSTEM_PROMPT,
    LLM_USER_PROMPT_TEMPLATE,
    categorise_from_text,
    regex_detect,
)

# ── Emergency response templates ──────────────────────────────────────────────

_TEMPLATES_PATH = os.path.join(
    os.path.dirname(__file__), "..", "..", "api", "data", "emergency_responses.json"
)


def _load_templates() -> dict:
    try:
        with open(_TEMPLATES_PATH, "r") as f:
            return json.load(f)
    except Exception as e:
        logger.error("[safety_node] could not load emergency templates: %s", e)
        return {}


_TEMPLATES: dict = {}  # Lazy-loaded on first use


# ── Tier 1: Regex fast-path ────────────────────────────────────────────────────

def _regex_detect(query: str) -> str | None:
    """Tier 1: Fast regex scan. Delegates to emergency_keywords.regex_detect."""
    return regex_detect(query)


# ── Tier 2: LLM classifier ────────────────────────────────────────────────────

async def _llm_classify(query: str, ollama_base_url: str, model: str) -> bool:
    """
    Tier 2: LLM-based emergency classification.
    Returns True if emergency, False if clear.
    Falls back to False (CLEAR) on any error.
    """
    import httpx

    user_prompt = LLM_USER_PROMPT_TEMPLATE.format(query=query)

    for attempt in range(2):  # 1 retry on bad output
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{ollama_base_url}/api/generate",
                    json={
                        "model": model,
                        "system": LLM_SYSTEM_PROMPT,
                        "prompt": user_prompt,
                        "stream": False,
                        "options": {
                            "temperature": 0.0,
                            "num_predict": 5,
                            "top_p": 1.0,
                        },
                    },
                )
                resp.raise_for_status()
                raw = resp.json().get("response", "").strip().upper()

                if "YES" in raw:
                    return True
                if "NO" in raw:
                    return False

                logger.warning(
                    "[safety_node] LLM returned ambiguous output on attempt %d: %r",
                    attempt + 1, raw[:20],
                )
        except Exception as e:
            logger.warning("[safety_node] LLM classifier error (attempt %d): %s", attempt + 1, e)
            break

    logger.warning("[safety_node] LLM classifier failed — defaulting to CLEAR")
    return False


def _get_template(emergency_type: str) -> dict:
    global _TEMPLATES
    if not _TEMPLATES:
        _TEMPLATES = _load_templates()
    return _TEMPLATES.get(emergency_type, _TEMPLATES.get("default", {
        "title": "Medical Emergency",
        "message": (
            "⚠️ This may be a medical emergency.\n\n"
            "Please call emergency services (112 / 911) immediately or go to "
            "the nearest emergency room.\n\n"
            "Do not wait — your safety is the priority."
        ),
    }))


# ── Node ──────────────────────────────────────────────────────────────────────

async def safety_node(state: dict) -> dict[str, Any]:
    """
    LangGraph node: two-tier medical emergency detection.

    Reads from state:  query, trace_id
    Writes to state:   emergency_detected, emergency_type, emergency_response,
                       node_timings["safety"]
    """
    t0 = time.monotonic()

    query = state.get("query", "")
    trace_id = state.get("trace_id", "")

    logger.info("[safety_node] trace_id=%s checking query=%r", trace_id, query[:60])

    emergency_type: str | None = None
    detection_method = "none"

    # Tier 1: Regex fast-path
    emergency_type = _regex_detect(query)
    if emergency_type:
        detection_method = "regex"
    else:
        # Tier 2: LLM classifier
        try:
            from config import get_settings
            settings = get_settings()
            is_emergency = await _llm_classify(
                query=query,
                ollama_base_url=settings.ollama_base_url,
                model=settings.ollama_chat_model,
            )
            if is_emergency:
                # Week 17: secondary categorisation from text keywords
                emergency_type = categorise_from_text(query)
                detection_method = "llm"
        except Exception as e:
            logger.warning("[safety_node] LLM classify failed entirely: %s", e)

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    timings = dict(state.get("node_timings", {}))
    timings["safety"] = elapsed_ms

    if emergency_type:
        template = _get_template(emergency_type)
        emergency_response = template.get("message", "")

        logger.warning(
            "[safety_node] EMERGENCY DETECTED trace_id=%s type=%s method=%s in %dms",
            trace_id, emergency_type, detection_method, elapsed_ms,
        )

        return {
            "emergency_detected": True,
            "emergency_type": emergency_type,
            "emergency_response": emergency_response,
            "answer": emergency_response,
            "had_context": False,
            "sources": [],
            "node_timings": timings,
        }

    logger.info(
        "[safety_node] trace_id=%s CLEAR (method=%s) in %dms",
        trace_id, detection_method, elapsed_ms,
    )

    return {
        "emergency_detected": False,
        "emergency_type": "",
        "emergency_response": "",
        "node_timings": timings,
    }


def route_after_safety(state: dict) -> str:
    if state.get("emergency_detected", False):
        return "__end__"
    return "input_sanitizer_node"
