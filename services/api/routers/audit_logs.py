"""
Audit Logs Router — Week 10 Admin API.

Provides a filterable, paginated view of every patient query.
Doctors use this to monitor AI behaviour, identify errors, and track emergency triggers.

Endpoints:
  GET /api/v1/audit-logs         — Paginated list with filters
  GET /api/v1/audit-logs/{id}    — Single log entry with full detail

Filters available:
  - date_from / date_to   : ISO-8601 date strings
  - was_flagged            : True to see only flagged (low-confidence) queries
  - emergency_triggered    : True to see only emergency-detected queries
  - limit / offset         : pagination

Why audit logs matter:
  - HIPAA requires audit trail of all PHI access (7-year retention)
  - Doctors can spot patterns: frequent flagging → knowledge base gaps
  - Emergency trigger count → signals whether safety layer is working
"""
import logging
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/audit-logs", tags=["Audit Logs"])

DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"


# ── Schemas ───────────────────────────────────────────────────────────────────

class AuditLogEntry(BaseModel):
    id: str
    raw_query: str
    rewritten_query: Optional[str]
    answer: Optional[str]
    confidence_score: Optional[float]
    was_flagged: bool
    emergency_triggered: bool
    retry_count: int
    latency_ms: Optional[int]
    created_at: str


class AuditLogDetail(AuditLogEntry):
    """Full detail including retrieved chunk IDs."""
    retrieved_chunk_ids: Optional[list[str]]
    session_id: Optional[str]


class AuditLogListResponse(BaseModel):
    logs: list[AuditLogEntry]
    total: int
    limit: int
    offset: int
    has_more: bool

    # Summary stats over the returned window
    flagged_count: int
    emergency_count: int
    avg_confidence: Optional[float]
    avg_latency_ms: Optional[float]


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("", response_model=AuditLogListResponse)
async def list_audit_logs(
    date_from: Optional[str] = Query(None, description="ISO-8601 start date (e.g. 2026-06-01)"),
    date_to: Optional[str] = Query(None, description="ISO-8601 end date (e.g. 2026-06-30)"),
    was_flagged: Optional[bool] = Query(None, description="Filter to flagged (low-confidence) queries only"),
    emergency_triggered: Optional[bool] = Query(None, description="Filter to emergency-detected queries only"),
    limit: int = Query(20, ge=1, le=100, description="Results per page"),
    offset: int = Query(0, ge=0, description="Page offset"),
):
    """
    List audit logs for the current doctor with optional filters.

    Use `was_flagged=true` to find queries that lacked confidence — these
    indicate knowledge base gaps worth filling.

    Use `emergency_triggered=true` to review all emergency detections — verify
    the safety layer is triggering correctly and not producing false positives.

    Results are ordered by `created_at DESC` (most recent first).
    """
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.audit_log import AuditLog
    from sqlalchemy import select, func, and_

    # Parse dates
    dt_from = dt_to = None
    try:
        if date_from:
            dt_from = datetime.fromisoformat(date_from)
        if date_to:
            dt_to = datetime.fromisoformat(date_to)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=f"Invalid date format: {e}")

    doctor_uuid = uuid.UUID(DEV_DOCTOR_ID)

    async with AsyncSessionLocal() as session:
        # Build filter conditions
        conditions = [AuditLog.doctor_id == doctor_uuid]
        if dt_from:
            conditions.append(AuditLog.created_at >= dt_from)
        if dt_to:
            conditions.append(AuditLog.created_at <= dt_to)
        if was_flagged is not None:
            conditions.append(AuditLog.was_flagged == was_flagged)
        if emergency_triggered is not None:
            conditions.append(AuditLog.emergency_triggered == emergency_triggered)

        where_clause = and_(*conditions)

        # Count total matching rows
        count_result = await session.execute(
            select(func.count(AuditLog.id)).where(where_clause)
        )
        total = count_result.scalar() or 0

        # Aggregate stats over the filtered window
        stats_result = await session.execute(
            select(
                func.count(AuditLog.id).filter(AuditLog.was_flagged == True).label("flagged_count"),
                func.count(AuditLog.id).filter(AuditLog.emergency_triggered == True).label("emergency_count"),
                func.avg(AuditLog.confidence_score).label("avg_confidence"),
                func.avg(AuditLog.latency_ms).label("avg_latency"),
            ).where(where_clause)
        )
        stats = stats_result.first()

        # Paginated data
        rows_result = await session.execute(
            select(AuditLog)
            .where(where_clause)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        logs = rows_result.scalars().all()

    return AuditLogListResponse(
        logs=[
            AuditLogEntry(
                id=str(log.id),
                raw_query=log.raw_query,
                rewritten_query=log.rewritten_query,
                answer=log.answer[:200] + "..." if log.answer and len(log.answer) > 200 else log.answer,
                confidence_score=log.confidence_score,
                was_flagged=log.was_flagged,
                emergency_triggered=log.emergency_triggered,
                retry_count=log.retry_count,
                latency_ms=log.latency_ms,
                created_at=log.created_at.isoformat(),
            )
            for log in logs
        ],
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + limit) < total,
        flagged_count=stats.flagged_count or 0,
        emergency_count=stats.emergency_count or 0,
        avg_confidence=round(float(stats.avg_confidence), 4) if stats.avg_confidence else None,
        avg_latency_ms=round(float(stats.avg_latency), 1) if stats.avg_latency else None,
    )


@router.get("/{log_id}", response_model=AuditLogDetail)
async def get_audit_log(log_id: str):
    """
    Get full detail for a single audit log entry.

    Includes the list of retrieved chunk IDs so you can trace exactly which
    documents contributed to the answer.
    """
    import os, sys
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import AsyncSessionLocal
    from models.audit_log import AuditLog
    from sqlalchemy import select

    try:
        log_uuid = uuid.UUID(log_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid log_id format")

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(AuditLog).where(
                AuditLog.id == log_uuid,
                AuditLog.doctor_id == uuid.UUID(DEV_DOCTOR_ID),
            )
        )
        log = result.scalar_one_or_none()

    if not log:
        raise HTTPException(status_code=404, detail="Audit log entry not found")

    chunk_ids = None
    if log.retrieved_chunk_ids:
        chunk_ids = [str(cid) for cid in log.retrieved_chunk_ids]

    return AuditLogDetail(
        id=str(log.id),
        raw_query=log.raw_query,
        rewritten_query=log.rewritten_query,
        answer=log.answer,
        confidence_score=log.confidence_score,
        was_flagged=log.was_flagged,
        emergency_triggered=log.emergency_triggered,
        retry_count=log.retry_count,
        latency_ms=log.latency_ms,
        created_at=log.created_at.isoformat(),
        retrieved_chunk_ids=chunk_ids,
        session_id=log.session_id,
    )
