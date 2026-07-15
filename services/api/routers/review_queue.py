"""
Review Queue Router — Week 10 Admin API.

The review queue holds patient queries that the AI couldn't answer confidently.
Doctors resolve them by writing a curated answer — this becomes the authoritative
response that gets surfaced to future patients asking the same question.

Endpoints:
  GET  /api/v1/review-queue           — List pending items (doctor's inbox)
  GET  /api/v1/review-queue/{id}      — Get a single item with full context
  PUT  /api/v1/review-queue/{id}      — Submit curated answer (resolve or dismiss)
  GET  /api/v1/review-queue/stats     — Counts by status

The curated_answer field (Week 11+) will be used by a future "curated knowledge"
retrieval path to preferentially serve doctor-verified answers over AI-generated ones.

Why this matters:
  Low-confidence queries represent gaps in the knowledge base. By forcing doctors
  to answer them explicitly, the system learns from real-world use patterns and
  builds a verified answer store that improves over time.

Week 15: bump cache_version after doctor submits a curated answer so semantic
  cache is invalidated and future patients get the corrected response.
"""
import logging
import uuid
from datetime import datetime
from typing import Optional, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/review-queue", tags=["Review Queue"])

DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"


# ── Schemas ───────────────────────────────────────────────────────────────────

class ReviewQueueItem(BaseModel):
    id: str
    original_query: str
    agent_answer: Optional[str]
    confidence_score: Optional[float]
    curated_answer: Optional[str]
    status: str
    created_at: str
    reviewed_at: Optional[str]


class ReviewQueueListResponse(BaseModel):
    items: list[ReviewQueueItem]
    total: int
    pending_count: int
    limit: int
    offset: int
    has_more: bool


class ReviewQueueStats(BaseModel):
    pending: int
    answered: int
    dismissed: int
    total: int


class ResolveRequest(BaseModel):
    action: Literal["answer", "dismiss"] = "answer"
    curated_answer: Optional[str] = None

    def validate_for_action(self):
        if self.action == "answer" and not (self.curated_answer or "").strip():
            raise ValueError(
                "curated_answer is required when action='answer'. "
                "Use action='dismiss' to discard without an answer."
            )


class ResolveResponse(BaseModel):
    id: str
    status: str
    reviewed_at: str
    curated_answer: Optional[str]
    updated: bool


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/stats", response_model=ReviewQueueStats)
async def get_review_queue_stats():
    """
    Get counts of review queue items by status.

    Use this to track the doctor's inbox health:
    - `pending > 0` → unreviewed flagged queries need attention
    - `answered` → doctor has provided curated responses
    - `dismissed` → queries discarded as not worth answering
    """
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.review_queue import ReviewQueue, ReviewStatus
    from sqlalchemy import select, func

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(
                ReviewQueue.status,
                func.count(ReviewQueue.id).label("count"),
            )
            .where(ReviewQueue.doctor_id == uuid.UUID(DEV_DOCTOR_ID))
            .group_by(ReviewQueue.status)
        )
        rows = result.all()

    counts = {row.status: row.count for row in rows}
    return ReviewQueueStats(
        pending=counts.get(ReviewStatus.PENDING, 0),
        answered=counts.get(ReviewStatus.ANSWERED, 0),
        dismissed=counts.get(ReviewStatus.DISMISSED, 0),
        total=sum(counts.values()),
    )


@router.get("", response_model=ReviewQueueListResponse)
async def list_review_queue(
    status: Optional[str] = Query(None, description="Filter by status: pending | answered | dismissed"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    """
    List review queue items for the current doctor.

    By default returns all items, newest first.
    Set `status=pending` to see only unresolved items (the doctor's inbox).

    Each item includes:
    - `original_query`: what the patient asked
    - `agent_answer`: what the AI said (may be empty if flagged at retrieval stage)
    - `confidence_score`: why it was flagged
    - `curated_answer`: the doctor's response (if resolved)
    """
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.review_queue import ReviewQueue, ReviewStatus
    from sqlalchemy import select, func, and_

    # Validate status filter
    valid_statuses = {ReviewStatus.PENDING, ReviewStatus.ANSWERED, ReviewStatus.DISMISSED}
    if status and status not in valid_statuses:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid status '{status}'. Must be one of: {sorted(valid_statuses)}"
        )

    doctor_uuid = uuid.UUID(DEV_DOCTOR_ID)

    async with AsyncSessionLocal() as session:
        conditions = [ReviewQueue.doctor_id == doctor_uuid]
        if status:
            conditions.append(ReviewQueue.status == status)
        where_clause = and_(*conditions)

        total = (await session.execute(
            select(func.count(ReviewQueue.id)).where(where_clause)
        )).scalar() or 0

        pending_count = (await session.execute(
            select(func.count(ReviewQueue.id)).where(
                ReviewQueue.doctor_id == doctor_uuid,
                ReviewQueue.status == ReviewStatus.PENDING,
            )
        )).scalar() or 0

        items_result = await session.execute(
            select(ReviewQueue)
            .where(where_clause)
            .order_by(ReviewQueue.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        items = items_result.scalars().all()

    return ReviewQueueListResponse(
        items=[
            ReviewQueueItem(
                id=str(item.id),
                original_query=item.original_query,
                agent_answer=item.agent_answer,
                confidence_score=item.confidence_score,
                curated_answer=item.curated_answer,
                status=item.status,
                created_at=item.created_at.isoformat(),
                reviewed_at=item.reviewed_at.isoformat() if item.reviewed_at else None,
            )
            for item in items
        ],
        total=total,
        pending_count=pending_count,
        limit=limit,
        offset=offset,
        has_more=(offset + limit) < total,
    )


@router.get("/{item_id}", response_model=ReviewQueueItem)
async def get_review_queue_item(item_id: str):
    """Get a single review queue item with full context."""
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.review_queue import ReviewQueue
    from sqlalchemy import select

    try:
        item_uuid = uuid.UUID(item_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid item_id format")

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(ReviewQueue).where(
                ReviewQueue.id == item_uuid,
                ReviewQueue.doctor_id == uuid.UUID(DEV_DOCTOR_ID),
            )
        )
        item = result.scalar_one_or_none()

    if not item:
        raise HTTPException(status_code=404, detail="Review queue item not found")

    return ReviewQueueItem(
        id=str(item.id),
        original_query=item.original_query,
        agent_answer=item.agent_answer,
        confidence_score=item.confidence_score,
        curated_answer=item.curated_answer,
        status=item.status,
        created_at=item.created_at.isoformat(),
        reviewed_at=item.reviewed_at.isoformat() if item.reviewed_at else None,
    )


@router.put("/{item_id}", response_model=ResolveResponse)
async def resolve_review_queue_item(item_id: str, body: ResolveRequest):
    """
    Resolve a review queue item by providing a curated answer or dismissing it.

    **action=answer** (default):
      The doctor writes a medically accurate answer. This is stored as
      `curated_answer` and sets `status=answered`. Future versions of the
      patient portal will surface this answer for similar queries.

    **action=dismiss**:
      Marks the query as dismissed (e.g. spam, test query, out of scope).
      Sets `status=dismissed`. No answer is stored.

    Both actions set `reviewed_at` to the current timestamp for audit purposes.

    Once resolved, items are **not** re-queued. Use `GET /review-queue?status=answered`
    to see resolved items.
    """
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.review_queue import ReviewQueue, ReviewStatus
    from sqlalchemy import select

    try:
        item_uuid = uuid.UUID(item_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid item_id format")

    # Validate before touching the DB
    try:
        body.validate_for_action()
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(ReviewQueue).where(
                ReviewQueue.id == item_uuid,
                ReviewQueue.doctor_id == uuid.UUID(DEV_DOCTOR_ID),
            )
        )
        item = result.scalar_one_or_none()

        if not item:
            raise HTTPException(status_code=404, detail="Review queue item not found")

        if item.status != ReviewStatus.PENDING:
            raise HTTPException(
                status_code=409,
                detail=f"Item is already {item.status!r}. "
                       "Only pending items can be resolved."
            )

        now = datetime.utcnow()

        if body.action == "answer":
            item.status = ReviewStatus.ANSWERED
            item.curated_answer = body.curated_answer
        else:
            item.status = ReviewStatus.DISMISSED
            item.curated_answer = None

        item.reviewed_at = now

        session.add(item)
        await session.commit()
        await session.refresh(item)

    logger.info(
        "ReviewQueue item %s resolved: action=%s doctor=%s",
        item_id, body.action, DEV_DOCTOR_ID,
    )

    # Week 15: bump cache_version so semantic cache is invalidated.
    # A doctor's curated answer changes the "correct" response for that query.
    if body.action == "answer":
        try:
            from sqlalchemy import text as sa_text
            from database import AsyncSessionLocal as _db
            async with _db() as s:
                await s.execute(
                    sa_text("UPDATE doctors SET cache_version = cache_version + 1 WHERE id = :did::uuid"),
                    {"did": DEV_DOCTOR_ID},
                )
                await s.commit()
        except Exception as exc:
            logger.warning("cache_version bump failed after review resolution: %s", exc)

    return ResolveResponse(
        id=str(item.id),
        status=item.status,
        reviewed_at=item.reviewed_at.isoformat(),
        curated_answer=item.curated_answer,
        updated=True,
    )
