"""
OutputValidatorNode — scores the generated answer and routes low-confidence
responses to the doctor's review queue.

Why output validation?
  The generator always produces an answer (it can't truly "know" if it's wrong),
  but some answers are riskier than others:
    - Answers built from very few chunks are less grounded
    - Answers from supplementary/low-trust sources need doctor review
    - Answers below the doctor's configured confidence threshold get flagged

  This node writes flagged queries to the `review_queue` table so the doctor
  can provide a curated answer via the admin portal (Week 11).

Confidence score calculation:
  confidence_score = weighted average of the top chunk similarities
  Weighting: trust_level multiplier × RRF similarity score

  trust_level multipliers:
    primary      → ×1.3  (textbooks, primary guidelines)
    standard     → ×1.0  (standard references)
    supplementary → ×0.7  (supplementary/lower-confidence sources)

  score is clipped to [0.0, 1.0].

Routing:
  - If confidence_score < doctor.confidence_threshold → flag to review_queue
  - Always passes through (generator output is returned regardless of flag)

Graph position (Week 8):
  generator_node
    → output_validator_node
      → END
"""
import logging
import sys
import os
import time
import uuid
from typing import Any

logger = logging.getLogger(__name__)

_api_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "api"))
if _api_dir not in sys.path:
    sys.path.insert(0, _api_dir)

# ── Confidence score calculation ──────────────────────────────────────────────

# Trust-level multipliers (same as used in RRF re-ranking, Issue 13)
_TRUST_MULTIPLIERS = {
    "primary": 1.3,
    "standard": 1.0,
    "supplementary": 0.7,
}

# Default confidence threshold if doctor setting is missing
_DEFAULT_CONFIDENCE_THRESHOLD = 0.65


def _compute_confidence(chunks: list[dict]) -> float:
    """
    Compute a confidence score for the generated answer.

    Uses the top 3 retrieved chunks' similarity scores, weighted by trust_level.
    Returns a value in [0.0, 1.0].
    """
    if not chunks:
        return 0.0

    # Use top 3 chunks by similarity
    top_chunks = sorted(chunks, key=lambda c: c.get("similarity", 0.0), reverse=True)[:3]

    weighted_scores = []
    for chunk in top_chunks:
        sim = chunk.get("similarity", 0.0)
        trust = chunk.get("trust_level", "standard")
        multiplier = _TRUST_MULTIPLIERS.get(trust, 1.0)
        weighted_scores.append(sim * multiplier)

    if not weighted_scores:
        return 0.0

    # Average of weighted scores, normalized to [0, 1]
    # RRF scores are typically 0.008–0.020; multiply by 50 to map to 0.4–1.0 range
    raw_avg = sum(weighted_scores) / len(weighted_scores)
    scaled = min(raw_avg * 50, 1.0)   # Scale so 0.020 RRF → 1.0

    return round(scaled, 4)


async def _write_to_review_queue(
    doctor_id: str,
    original_query: str,
    agent_answer: str,
    confidence_score: float,
    trace_id: str,
    rewrite_history: list[str],
) -> str | None:
    """
    Write a flagged query to the review_queue table.

    Returns the review_queue row UUID as a string, or None if write failed.
    """
    try:
        from database import AsyncSessionLocal
        from models.review_queue import ReviewQueue, ReviewStatus

        # Include rewrite history in the query field if rewrites happened
        stored_query = original_query
        if rewrite_history:
            stored_query = (
                f"{original_query}\n\n"
                f"[Attempted rewrites: {'; '.join(rewrite_history)}]"
            )

        rq_id = uuid.uuid4()
        row = ReviewQueue(
            id=rq_id,
            doctor_id=uuid.UUID(doctor_id),
            original_query=stored_query,
            agent_answer=agent_answer[:2000] if agent_answer else None,
            confidence_score=confidence_score,
            status=ReviewStatus.PENDING,
        )

        async with AsyncSessionLocal() as session:
            session.add(row)
            await session.commit()

        logger.info(
            "[output_validator] flagged to review_queue: id=%s trace_id=%s confidence=%.4f",
            rq_id, trace_id, confidence_score,
        )
        return str(rq_id)

    except Exception as e:
        logger.error(
            "[output_validator] failed to write review_queue: trace_id=%s error=%s",
            trace_id, e,
        )
        return None


# ── Node ──────────────────────────────────────────────────────────────────────

async def output_validator_node(state: dict) -> dict[str, Any]:
    """
    LangGraph node: answer quality scoring and review queue routing.

    Reads from state:  retrieved_chunks, answer, doctor_id, query, trace_id,
                       rewrite_history
    Writes to state:   confidence_score, flagged_for_review, review_queue_id,
                       node_timings["output_validator"]

    This node runs AFTER generator_node. It does NOT block the answer —
    even flagged answers are returned to the patient. The flag tells the doctor
    that their curated answer should replace this one next time.
    """
    t0 = time.monotonic()

    chunks = state.get("retrieved_chunks", [])
    answer = state.get("answer", "")
    doctor_id = state.get("doctor_id", "")
    original_query = state.get("query", "")
    trace_id = state.get("trace_id", "")
    rewrite_history = state.get("rewrite_history", [])

    # ── Compute confidence score ───────────────────────────────────────────────
    confidence_score = _compute_confidence(chunks)

    # ── Get confidence threshold from doctor settings ─────────────────────────
    confidence_threshold = _DEFAULT_CONFIDENCE_THRESHOLD
    try:
        from database import AsyncSessionLocal
        from models.doctor import Doctor
        from sqlalchemy import select

        async with AsyncSessionLocal() as session:
            result = await session.execute(
                select(Doctor.confidence_threshold).where(
                    Doctor.id == uuid.UUID(doctor_id)
                )
            )
            threshold_val = result.scalar_one_or_none()
            if threshold_val is not None:
                confidence_threshold = threshold_val
    except Exception as e:
        logger.warning(
            "[output_validator] could not load doctor threshold: %s — using default %.2f",
            e, confidence_threshold,
        )

    # ── Flag if below threshold ────────────────────────────────────────────────
    flagged = confidence_score < confidence_threshold
    review_queue_id = None

    logger.info(
        "[output_validator] trace_id=%s confidence=%.4f threshold=%.2f flagged=%s",
        trace_id, confidence_score, confidence_threshold, flagged,
    )

    if flagged and answer and doctor_id:
        review_queue_id = await _write_to_review_queue(
            doctor_id=doctor_id,
            original_query=original_query,
            agent_answer=answer,
            confidence_score=confidence_score,
            trace_id=trace_id,
            rewrite_history=rewrite_history,
        )

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    timings = dict(state.get("node_timings", {}))
    timings["output_validator"] = elapsed_ms

    return {
        "confidence_score": confidence_score,
        "flagged_for_review": flagged,
        "review_queue_id": review_queue_id,
        "node_timings": timings,
    }
