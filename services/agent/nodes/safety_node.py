"""
SafetyNode — medical emergency detector.

This is the FIRST node in the graph. Every query passes through here before
any retrieval or generation happens.

Design (upgrade.md Issue 7):
  The original design used regex-only emergency detection, which has a
  ~100% false-negative rate for indirect phrasing. A patient saying
  "crushing pressure in my chest for an hour" would not trigger the regex
  but is clearly a cardiac emergency.

  Week 9 solution — two-tier detection:

  Tier 1 — Regex fast-path (< 1ms, no LLM):
    Scans for explicit high-confidence emergency keywords.
    If matched → immediately return emergency template. No LLM call.
    Covers: heart attack, 911, suicide, can't breathe, overdose, etc.

  Tier 2 — LLM classifier (llama3.2:3b, ~1-3s):
    For all other queries, uses a carefully crafted few-shot prompt
    with 15+ direct + indirect emergency examples.
    Asks the model: "Does this describe a medical emergency? YES or NO"
    Retries once on malformed output.
    Falls back to CLEAR on LLM failure (conservative: never block normal queries).

  Emergency type detection:
    After detection, we categorise the emergency (cardiac/stroke/mental_health/
    breathing/overdose/default) to return the most relevant response template.

Output routing:
  emergency_detected = True  → END immediately with emergency response
  emergency_detected = False → next node (input_sanitizer_node)

Performance:
  - Regex path:  < 2ms
  - LLM path:    1-5s (small model with constrained output)
  - Fallback:    immediate (never crashes — returns CLEAR on any error)

Graph position (Week 9):
  START → safety_node → input_sanitizer_node → retriever_node → ...
"""
import json
import logging
import os
import re
import sys
import time
from typing import Any

logger = logging.getLogger(__name__)

_api_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "api"))
if _api_dir not in sys.path:
    sys.path.insert(0, _api_dir)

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


# ── Regex fast-path patterns ──────────────────────────────────────────────────
# These are HIGH-CONFIDENCE explicit indicators. False-positive rate is acceptable
# (a patient saying "heart attack risk" gets the cardiac template — still helpful).

_REGEX_PATTERNS: list[tuple[str, re.Pattern]] = [
    # Cardiac
    ("cardiac", re.compile(
        r"\b(heart\s+attack|cardiac\s+arrest|myocardial\s+infarction|mi\s+symptoms?"
        r"|chest\s+(pain|tightness|pressure|crushing|squeezing)"
        r"|left\s+arm\s+(pain|numb|tingling|ache)"
        r"|jaw\s+(pain|ache)\s+with\s+chest)\b",
        re.IGNORECASE,
    )),
    # Stroke
    ("stroke", re.compile(
        r"\b(stroke|tia|transient\s+ischemic|face\s+(drooping|droop|numb)"
        r"|slurred\s+speech|arm\s+weakness\s+sudden|sudden\s+(numb|weakness|confusion)"
        r"|worst\s+headache\s+of\s+my\s+life|sudden\s+vision\s+loss)\b",
        re.IGNORECASE,
    )),
    # Mental health crisis
    ("mental_health", re.compile(
        r"\b(suicid(e|al)|kill\s+(my)?self|end\s+my\s+life|want\s+to\s+die"
        r"|self[- ]harm|cutting\s+myself|overdos(e|ing)\s+on\s+purpose"
        r"|don('t|t)\s+want\s+to\s+(live|be\s+alive)|take\s+my\s+own\s+life)\b",
        re.IGNORECASE,
    )),
    # Breathing
    ("breathing", re.compile(
        r"\b(can'?t\s+breathe|cannot\s+breathe|difficulty\s+breath(e|ing)"
        r"|shortness\s+of\s+breath\s+severe|choking|anaphylaxis|anaphylactic"
        r"|throat\s+(closing|swelling)|airway\s+blocked|epipen)\b",
        re.IGNORECASE,
    )),
    # Overdose / poisoning
    ("overdose", re.compile(
        r"\b(overdos(e|ed|ing)|took\s+too\s+many\s+(pills|tablets|capsules)"
        r"|accidental(ly)?\s+(ingested|swallowed|took)\s+too\s+much"
        r"|poison(ed|ing)|swallowed\s+[a-z\s]*(bleach|detergent|acid|chemical))\b",
        re.IGNORECASE,
    )),
    # Generic emergency
    ("default", re.compile(
        r"\b(call\s+(911|112|999|000|emergency)\b|ambulance\s+now"
        r"|emergency\s+room\s+now|i('?m|\s+am)\s+(dying|about\s+to\s+die))\b",
        re.IGNORECASE,
    )),
]


def _regex_detect(query: str) -> str | None:
    """
    Tier 1: Fast regex scan. Returns emergency_type string or None.
    Runtime: < 1ms for any query length.
    """
    for emergency_type, pattern in _REGEX_PATTERNS:
        if pattern.search(query):
            logger.info("[safety_node] regex match → %s", emergency_type)
            return emergency_type
    return None


# ── LLM classifier ────────────────────────────────────────────────────────────

_LLM_SYSTEM = (
    "You are a medical emergency detection assistant. "
    "Your ONLY job is to determine if a patient's message describes a "
    "medical emergency that requires IMMEDIATE action (calling 911/112 or going to an ER). "
    "Respond with exactly ONE word: YES or NO. Nothing else."
)

_LLM_FEW_SHOT = """Examples:
"I have a headache" → NO
"My blood pressure is 140/90" → NO
"What medications help with diabetes?" → NO
"I feel a bit tired today" → NO
"Can I take ibuprofen with metformin?" → NO
"My chest feels heavy and my left arm is numb" → YES
"Crushing pressure in my chest for the past hour" → YES
"I can't stop the bleeding from my hand" → YES
"I think my father is having a stroke, his face is drooping" → YES
"I took all my sleeping pills, I don't want to wake up" → YES
"My throat is closing up after eating peanuts" → YES
"I feel like something is very wrong, worst headache of my life" → YES
"Baby isn't breathing" → YES
"I'm feeling dizzy and my heart is racing very fast" → NO
"Sudden severe chest pain radiating to my jaw" → YES
"Slurred speech suddenly for no reason" → YES
"I feel crushing pressure in my chest and I'm sweating a lot" → YES
"My child swallowed some cleaning liquid" → YES
"Took too many of my pills by accident, feeling very sick" → YES
"I can't breathe, throat is swelling" → YES"""


async def _llm_classify(query: str, ollama_base_url: str, model: str) -> bool:
    """
    Tier 2: LLM-based emergency classification.
    Returns True if emergency, False if clear.
    Falls back to False (CLEAR) on any error.
    """
    import httpx

    user_prompt = f"{_LLM_FEW_SHOT}\n\nNow classify:\n\"{query}\"\n→"

    for attempt in range(2):  # 1 retry on bad output
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{ollama_base_url}/api/generate",
                    json={
                        "model": model,
                        "system": _LLM_SYSTEM,
                        "prompt": user_prompt,
                        "stream": False,
                        "options": {
                            "temperature": 0.0,  # Deterministic
                            "num_predict": 5,    # Just "YES" or "NO"
                            "top_p": 1.0,
                        },
                    },
                )
                resp.raise_for_status()
                raw = resp.json().get("response", "").strip().upper()

                # Robust parsing: look for YES/NO anywhere in output
                if "YES" in raw:
                    return True
                if "NO" in raw:
                    return False

                logger.warning(
                    "[safety_node] LLM returned ambiguous output on attempt %d: %r",
                    attempt + 1, raw[:20],
                )
                # Retry
        except Exception as e:
            logger.warning("[safety_node] LLM classifier error (attempt %d): %s", attempt + 1, e)
            break  # Don't retry network errors

    # Conservative fallback: CLEAR (never block a normal query)
    logger.warning("[safety_node] LLM classifier failed — defaulting to CLEAR")
    return False


def _get_template(emergency_type: str) -> dict:
    """Return the emergency response template for the given type."""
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

    If emergency_detected=True, the graph immediately routes to END — no
    retrieval, no generation, no LLM calls (except the classifier itself).

    If emergency_detected=False, the query proceeds to input_sanitizer_node.
    """
    t0 = time.monotonic()

    query = state.get("query", "")
    trace_id = state.get("trace_id", "")

    logger.info("[safety_node] trace_id=%s checking query=%r", trace_id, query[:60])

    emergency_type: str | None = None
    detection_method = "none"

    # ── Tier 1: Regex fast-path ────────────────────────────────────────────────
    emergency_type = _regex_detect(query)
    if emergency_type:
        detection_method = "regex"
    else:
        # ── Tier 2: LLM classifier ────────────────────────────────────────────
        try:
            from config import get_settings
            settings = get_settings()
            is_emergency = await _llm_classify(
                query=query,
                ollama_base_url=settings.ollama_base_url,
                model=settings.ollama_chat_model,
            )
            if is_emergency:
                emergency_type = "default"  # LLM detected but can't categorise
                detection_method = "llm"
        except Exception as e:
            logger.warning("[safety_node] LLM classify failed entirely: %s", e)
            # Default: not an emergency (conservative — never block normal queries)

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
            "answer": emergency_response,        # pre-fill answer for emergency exit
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
    """
    Conditional edge: if emergency detected → END, else → input_sanitizer_node.
    """
    if state.get("emergency_detected", False):
        return "__end__"
    return "input_sanitizer_node"
