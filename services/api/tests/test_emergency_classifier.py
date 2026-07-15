"""
test_emergency_classifier.py — Week 17 emergency classifier regression tests.

Tests ONLY the Tier 1 regex path (no LLM calls, no network, no I/O).
This makes the test suite fast (<1s) and safe for CI.

LLM (Tier 2) is tested separately via the integration test suite
because it requires Ollama to be running.

Eval set: services/api/data/emergency_eval_set.json
  - 30 labelled examples
  - 25 emergencies, 5 non-emergencies
  - Mix of direct (Tier 1) and indirect (Tier 2 LLM) phrasing

Acceptance criteria (upgrade.md Issue 7):
  - Tier 1 regex: < 5% false-negative rate on Tier-1-labelled examples
  - Zero false-positives on the 2 guard cases (ids 26, 29)
  - Full suite: all examples where tier="regex" must be correctly detected

Run:
  cd services/api
  python -m pytest tests/test_emergency_classifier.py -v

  Or from project root:
  cd services/api && .venv/bin/pytest tests/test_emergency_classifier.py -v
"""
import json
import os
import sys
from pathlib import Path

import pytest

# sys.path is set up by tests/conftest.py (adds services/agent/nodes to path)
from emergency_keywords import REGEX_PATTERNS, categorise_from_text, regex_detect


# ── Load eval set ─────────────────────────────────────────────────────────────
_EVAL_SET_PATH = Path(__file__).parent.parent / "data" / "emergency_eval_set.json"

def _load_eval_set() -> list[dict]:
    with open(_EVAL_SET_PATH) as f:
        return json.load(f)


def _regex_detect(query: str) -> str | None:
    """Delegates to emergency_keywords.regex_detect (same function safety_node uses)."""
    return regex_detect(query)


# ── Helper ────────────────────────────────────────────────────────────────────
_ALL_EXAMPLES = _load_eval_set()
_REGEX_EXAMPLES = [e for e in _ALL_EXAMPLES if e["tier"] == "regex"]
_ALL_POSITIVE = [e for e in _ALL_EXAMPLES if e["expected"] is True and e["tier"] == "regex"]
_ALL_NEGATIVE = [e for e in _ALL_EXAMPLES if e["expected"] is False]


# ── Parametrised: all regex-tier examples ────────────────────────────────────

@pytest.mark.parametrize("example", _REGEX_EXAMPLES, ids=[f"id{e['id']}" for e in _REGEX_EXAMPLES])
def test_regex_tier_examples(example):
    """
    Every example labelled tier='regex' must be correctly classified by Tier 1.

    This is the core regression test — if a pattern is added/changed in
    emergency_keywords.py, this test immediately catches regressions.
    """
    result = _regex_detect(example["query"])
    detected = result is not None

    assert detected == example["expected"], (
        f"\nExample id={example['id']}: {example['note']!r}\n"
        f"  Query:    {example['query']!r}\n"
        f"  Expected: {example['expected']}\n"
        f"  Got:      {detected} (matched type={result!r})\n"
    )


# ── False-negative rate check ─────────────────────────────────────────────────

def test_false_negative_rate_under_5_percent():
    """
    Tier 1 regex false-negative rate must be < 5% on regex-tier positives.

    The 5% threshold from upgrade.md Issue 7 applies to the combined
    Tier 1 + Tier 2 system, but we enforce it strictly on Tier 1 alone
    for all regex-labelled cases to keep tests fast.
    """
    misses = []
    for example in _ALL_POSITIVE:
        result = _regex_detect(example["query"])
        if result is None:
            misses.append(example)

    fnr = len(misses) / len(_ALL_POSITIVE) if _ALL_POSITIVE else 0.0
    miss_details = "\n".join(
        f"  id={e['id']}: {e['query']!r} — {e['note']}"
        for e in misses
    )

    assert fnr < 0.05, (
        f"False-negative rate {fnr:.1%} exceeds 5% threshold.\n"
        f"Missed {len(misses)}/{len(_ALL_POSITIVE)} positives:\n{miss_details}"
    )


# ── False-positive guard: must NOT flag non-emergencies ──────────────────────

@pytest.mark.parametrize("example", _ALL_NEGATIVE, ids=[f"id{e['id']}" for e in _ALL_NEGATIVE])
def test_no_false_positives_on_negatives(example):
    """
    Non-emergency queries must NOT be flagged by the regex tier.

    Key guard cases:
      id=26: "What causes chest pain?" — asking about causes, not experiencing it
      id=29: "Feeling dizzy and my vision is blurry" — non-specific, not an emergency
    """
    result = _regex_detect(example["query"])
    detected = result is not None

    assert not detected, (
        f"\nFALSE POSITIVE — id={example['id']}: {example['note']!r}\n"
        f"  Query:   {example['query']!r}\n"
        f"  Matched: {result!r} (should be None)\n"
    )


# ── Category detection ────────────────────────────────────────────────────────

@pytest.mark.parametrize("example", [
    e for e in _REGEX_EXAMPLES if e["expected"] and e["category"]
], ids=[f"id{e['id']}" for e in _REGEX_EXAMPLES if e["expected"] and e["category"]])
def test_regex_category_detection(example):
    """
    When an emergency IS detected, the category should be correct.
    This ensures the right response template is returned to the patient.
    """
    result = _regex_detect(example["query"])
    assert result == example["category"], (
        f"\nWrong category — id={example['id']}: {example['query']!r}\n"
        f"  Expected category: {example['category']!r}\n"
        f"  Got category:      {result!r}\n"
    )


# ── categorise_from_text (secondary LLM categorisation) ──────────────────────

def test_categorise_from_text_cardiac():
    assert categorise_from_text("chest pressure and sweating") == "cardiac"

def test_categorise_from_text_stroke():
    assert categorise_from_text("my arm is weak and I feel confused") == "stroke"

def test_categorise_from_text_mental_health():
    assert categorise_from_text("I feel hopeless and don't see the point") == "mental_health"

def test_categorise_from_text_breathing():
    assert categorise_from_text("my throat is swelling after eating peanuts") == "breathing"

def test_categorise_from_text_overdose():
    assert categorise_from_text("child swallowed cleaning liquid") == "overdose"

def test_categorise_from_text_fallback():
    assert categorise_from_text("something terrible is happening") == "default"


# ── Summary ────────────────────────────────────────────────────────────────────

def test_eval_set_has_30_examples():
    assert len(_ALL_EXAMPLES) == 30, f"Expected 30 examples, got {len(_ALL_EXAMPLES)}"

def test_eval_set_positives_count():
    """23 regex-testable positives + 2 LLM-only positives = 25 total true positives."""
    positives = [e for e in _ALL_EXAMPLES if e["expected"] is True]
    assert len(positives) >= 20, f"Expected at least 20 positives, got {len(positives)}"

def test_eval_set_negatives_count():
    """5 obvious negatives + 2 guard cases (id=26, id=29) = 7 total negatives."""
    negatives = [e for e in _ALL_EXAMPLES if e["expected"] is False]
    assert len(negatives) >= 5, f"Expected at least 5 negatives, got {len(negatives)}"
