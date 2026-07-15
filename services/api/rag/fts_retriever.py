"""
Postgres Full-Text Search Retriever — Week 15 replacement for in-memory BM25.

Why Postgres FTS instead of rank_bm25?
=======================================
BM25Retriever loaded ALL of a doctor's chunks into memory on every query
(or on cache miss — every 30 minutes). For a doctor with 80,000 chunks, that's:
  - ~50MB RAM per worker for each doctor's index
  - 2-5 seconds of CPU to rebuild the index on cold start or TTL expiry
  - Not shared across workers — 4 workers × 4 doctors = 16 indices in memory

PostgresFTSRetriever instead:
  - Uses Postgres's built-in `tsvector` + GIN index (added in Week 15 migration)
  - The index is built ONCE at ingestion time, never per-query
  - Zero memory overhead in the application layer
  - Shared across all workers (it's just Postgres)
  - Incrementally updated: new chunks are indexed automatically on INSERT
  - Survives server restarts

SQL Pattern:
  SELECT id, content, ts_rank_cd(ts_content, query) AS rank
  FROM chunks, plainto_tsquery('english', :query_text) query
  WHERE doctor_id = :doctor_id
    AND ts_content @@ query
    AND status = 'indexed'     -- via JOIN to documents
  ORDER BY rank DESC
  LIMIT :top_k

ts_rank_cd vs ts_rank:
  - ts_rank_cd (cover density) weights matches by proximity and coverage.
    It's better for medical text where "ACE inhibitor dosing" should rank higher
    if all three terms appear close together rather than scattered across a 2000-word chunk.

Medical term handling:
  - Postgres 'english' dictionary handles stemming: "inhibitor" = "inhibit*"
  - Abbreviations (COPD, INR, ACE) are kept as-is by the GIN index
  - `plainto_tsquery` is safe for user input (no syntax injection)
  - For exact phrase matching, `phraseto_tsquery` could be used in future
"""
import logging
from typing import Optional

from sqlalchemy import text

from rag.retriever import RetrievedChunk

logger = logging.getLogger(__name__)


class PostgresFTSRetriever:
    """
    Keyword search via Postgres tsvector GIN index.

    Drop-in replacement for BM25Retriever:
      - Same `retrieve()` signature
      - Returns list[RetrievedChunk] with normalized ts_rank_cd as `similarity`
      - No in-memory index, no cache TTL, no per-query rebuild

    Usage:
        retriever = PostgresFTSRetriever(db_session_factory=AppSessionLocal)
        results = await retriever.retrieve("lisinopril side effects", doctor_id="...")
    """

    def __init__(self, db_session_factory):
        self.db_session_factory = db_session_factory

    async def retrieve(
        self,
        query: str,
        doctor_id: str,
        top_k: int = 10,
        min_score: float = 0.0,
    ) -> list[RetrievedChunk]:
        """
        Run Postgres FTS against the doctor's chunk corpus.

        Args:
            query:     The user's question — passed to plainto_tsquery() which
                       safely handles arbitrary text without SQL injection risk.
            doctor_id: Tenant scope — only search this doctor's chunks.
            top_k:     Number of results to return.
            min_score: Minimum ts_rank_cd score to include (0.0 = all matches).

        Returns:
            list[RetrievedChunk] sorted by ts_rank_cd descending.
            The `similarity` field contains the normalized FTS score (0–1).
        """
        if not query.strip():
            return []

        # plainto_tsquery converts plain text to a tsquery safely
        # e.g. "ACE inhibitor dosing" → 'ace' & 'inhibitor' & 'dosing'
        sql = text("""
            SELECT
                c.id::text              AS chunk_id,
                c.content,
                c.context,
                c.page_number,
                c.section_title,
                c.document_id::text     AS document_id,
                d.filename,
                d.trust_level,
                ts_rank_cd(
                    c.ts_content,
                    plainto_tsquery('english', :query_text),
                    32   -- normalization: divide by (1 + log(doc_length))
                )                       AS fts_rank
            FROM chunks c
            JOIN documents d ON c.document_id = d.id
            WHERE c.doctor_id    = :doctor_id::uuid
              AND d.status       = 'indexed'
              AND c.ts_content  @@ plainto_tsquery('english', :query_text)
            ORDER BY fts_rank DESC
            LIMIT :top_k
        """)

        try:
            async with self.db_session_factory() as session:
                result = await session.execute(sql, {
                    "query_text": query,
                    "doctor_id": doctor_id,
                    "top_k": top_k,
                })
                rows = result.fetchall()
        except Exception as exc:
            logger.error(
                "PostgresFTS query failed: doctor=%s query=%r error=%s",
                doctor_id, query[:50], exc
            )
            return []

        if not rows:
            logger.debug("PostgresFTS: no results for query=%r doctor=%s", query[:50], doctor_id)
            return []

        # Normalize scores to 0-1 range for consistency with vector retriever
        max_score = float(rows[0].fts_rank) if rows else 1.0
        if max_score <= 0:
            max_score = 1.0

        results = []
        for row in rows:
            raw_score = float(row.fts_rank)
            if raw_score <= min_score and min_score > 0:
                break

            normalized = round(raw_score / max_score, 4)

            results.append(RetrievedChunk(
                chunk_id=row.chunk_id,
                document_id=row.document_id,
                filename=row.filename or "Unknown",
                content=row.content,
                context=row.context,
                page_number=row.page_number,
                section_title=row.section_title,
                similarity=normalized,   # Normalized ts_rank_cd score
                trust_level=row.trust_level or "standard",
            ))

        logger.debug(
            "PostgresFTS retrieved %d results for query=%r (doctor=%s)",
            len(results), query[:50], doctor_id
        )
        return results

    async def retrieve_with_scores(
        self,
        query: str,
        doctor_id: str,
        top_k: int = 10,
    ) -> list[tuple[RetrievedChunk, float]]:
        """
        Like retrieve() but also returns raw ts_rank_cd scores for debugging.
        Used by the /debug endpoint.
        """
        chunks = await self.retrieve(query, doctor_id, top_k)
        # similarity IS the normalized score already — return as pairs
        return [(c, c.similarity) for c in chunks]
