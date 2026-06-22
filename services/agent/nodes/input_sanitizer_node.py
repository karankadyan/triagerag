"""
InputSanitizerNode — detects and masks Personally Identifiable Information (PII)
from patient queries before the query is sent to retrieval or the LLM.

Why PII masking (upgrade.md context):
  Patients often include personal details in medical questions:
    "I'm John Smith, 45 years old, my phone is 9876543210..."
    "My email is john@example.com — I have been on metformin..."

  Sending these details to the LLM is unnecessary for clinical answering and
  creates data minimisation obligations. We mask them before retrieval so:
    1. The LLM never sees the patient's real name, phone, or email
    2. The retrieval index never embeds PII
    3. The audit_log stores the sanitized query, not the raw one

  PII handling strategy:
    - Detected PII is replaced with a typed placeholder: <PERSON>, <PHONE>, <EMAIL>
    - The ORIGINAL query is preserved in state for audit purposes
    - The SANITIZED query is used for all downstream nodes (retrieval + LLM)
    - We log that PII was found (without logging the PII itself)

Presidio configuration:
  Uses en_core_web_lg (spacy NER model) for PERSON, LOCATION, ORG detection.
  Falls back gracefully if presidio is not available (returns original query).

Performance note:
  First call loads the spacy model (~2-3s). Subsequent calls: ~20-50ms.
  Model is loaded once at module level and reused.

Graph position (Week 9):
  safety_node (CLEAR)
    → input_sanitizer_node
      → retriever_node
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

# ── PII entity types to mask ──────────────────────────────────────────────────

_PII_ENTITIES = [
    "PERSON",           # Names (John Smith, Dr. Patel)
    "PHONE_NUMBER",     # +91-9876543210, (555) 123-4567
    "EMAIL_ADDRESS",    # john@example.com
    "MEDICAL_LICENSE",  # Doctor licence numbers
    "US_SSN",           # US Social Security Number (pattern-based)
    "CREDIT_CARD",      # Credit card numbers (pattern-based)
    "IP_ADDRESS",       # IP addresses
    "DATE_TIME",        # Specific dates (DOB, appointment dates)
    # Note: Indian IDs (Aadhaar, PAN) require presidio-analyzer-extra package
    # and a custom Indian recognizer — deferred to Week 13 auth implementation.
]

# ── Lazy-loaded presidio instances ────────────────────────────────────────────

_analyzer = None
_anonymizer = None


def _get_presidio():
    """Lazy-load presidio. First call loads spacy model (~2-3s)."""
    global _analyzer, _anonymizer
    if _analyzer is None:
        try:
            from presidio_analyzer import AnalyzerEngine
            from presidio_anonymizer import AnonymizerEngine

            _analyzer = AnalyzerEngine()
            _anonymizer = AnonymizerEngine()
            logger.info("[input_sanitizer] presidio loaded successfully")
        except Exception as e:
            logger.warning("[input_sanitizer] presidio not available: %s — PII masking disabled", e)
    return _analyzer, _anonymizer


def _sanitize_query(query: str) -> tuple[str, list[str], bool]:
    """
    Sanitize PII from a query string.

    Returns:
        (sanitized_query, pii_types_found, pii_was_detected)

    If presidio is unavailable, returns the original query unchanged.
    """
    analyzer, anonymizer = _get_presidio()

    if analyzer is None or anonymizer is None:
        return query, [], False

    try:
        # Analyze: find PII entities
        results = analyzer.analyze(
            text=query,
            entities=_PII_ENTITIES,
            language="en",
        )

        if not results:
            return query, [], False

        # Anonymize: replace detected entities with placeholders
        anonymized = anonymizer.anonymize(text=query, analyzer_results=results)
        sanitized = anonymized.text

        pii_types = sorted(set(r.entity_type for r in results))

        return sanitized, pii_types, True

    except Exception as e:
        logger.warning("[input_sanitizer] sanitization failed: %s — using original query", e)
        return query, [], False


# ── Node ──────────────────────────────────────────────────────────────────────

async def input_sanitizer_node(state: dict) -> dict[str, Any]:
    """
    LangGraph node: PII detection and masking.

    Reads from state:  query, trace_id
    Writes to state:   sanitized_query, pii_found, pii_types, node_timings["sanitizer"]

    The retriever_node reads sanitized_query in preference to query.
    The original query is preserved in state.query (for audit_log).

    This node is synchronous internally but wrapped as async to fit the graph.
    """
    t0 = time.monotonic()

    query = state.get("query", "")
    trace_id = state.get("trace_id", "")

    logger.info("[input_sanitizer] trace_id=%s sanitizing query (%d chars)", trace_id, len(query))

    sanitized_query, pii_types, pii_detected = _sanitize_query(query)

    if pii_detected:
        logger.warning(
            "[input_sanitizer] trace_id=%s PII DETECTED: types=%s (query sanitized)",
            trace_id, pii_types,
        )
        # Log sanitized version for debugging — NEVER log the original if PII was found
        logger.debug("[input_sanitizer] sanitized query: %r", sanitized_query[:100])
    else:
        logger.info("[input_sanitizer] trace_id=%s no PII found", trace_id)

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    timings = dict(state.get("node_timings", {}))
    timings["sanitizer"] = elapsed_ms

    return {
        "sanitized_query": sanitized_query,
        "pii_found": pii_detected,
        "pii_types": pii_types,
        "node_timings": timings,
    }
