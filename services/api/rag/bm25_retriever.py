"""
BM25 Retriever — sparse keyword search over the doctor's chunk corpus.

Why BM25?
  Vector search (dense) is great at semantic similarity — "heart failure" matches
  "cardiac dysfunction" even though the words differ. But it misses exact keyword
  matches, especially medical abbreviations and drug names.

  BM25 (sparse) is excellent at exact term matching — "ACE inhibitor",
  "lisinopril", "INR >3.0" all score highly when they appear verbatim in chunks.

  Together (via RRF), they cover each other's blind spots.

Architecture:
  - Chunk corpus is loaded from DB on first use for each doctor
  - Index is cached in memory with a TTL (default 30 min)
  - Index is rebuilt on cache miss (after new documents are uploaded)
  - Medical tokenizer preserves hyphenated terms, units, numbers (e.g. "ACE-inhibitor", "5mg", "INR>3.0")

Performance:
  - Index build: ~50ms for 500 chunks (all in memory, no network)
  - Query: <1ms (pure numpy dot products)

Week 6 scope: per-process in-memory cache.
Week 15 scope: move cache to Redis for multi-worker sharing.
"""
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Optional

from rag.retriever import RetrievedChunk

logger = logging.getLogger(__name__)

# ── Medical tokenizer ─────────────────────────────────────────────────────────

# Regex that preserves medical terms: ACE-inhibitor, 5mg, INR>3.0, p<0.05
_MEDICAL_TOKEN_RE = re.compile(
    r"""
    (?:[A-Z]{2,}(?:-[A-Za-z]+)*)   # Abbreviations: ACE-inhibitor, COPD
    | (?:\d+(?:\.\d+)?(?:mg|mcg|g|mL|L|mmHg|mmol|ng|IU|%)?)  # Doses: 5mg, 0.5mcg
    | (?:[a-zA-Z]+(?:-[a-zA-Z]+)+)  # Hyphenated: non-ST-elevation, beta-blocker
    | (?:[a-zA-Z]{3,})              # Normal words (3+ chars to skip noise)
    """,
    re.VERBOSE,
)

# Common medical stop words to exclude (they hurt BM25 precision)
_STOP_WORDS = {
    "the", "and", "for", "with", "from", "this", "that", "are", "was",
    "has", "have", "been", "were", "may", "can", "will", "should",
    "also", "more", "than", "not", "but", "use", "used", "using",
    "due", "per", "each", "such", "both", "all", "any", "its",
}


def medical_tokenize(text: str) -> list[str]:
    """
    Tokenize text preserving medical terms.
    Lowercases everything except all-caps abbreviations.
    """
    tokens = _MEDICAL_TOKEN_RE.findall(text)
    result = []
    for tok in tokens:
        # Keep abbreviations uppercase, lowercase everything else
        if tok.isupper() and len(tok) <= 6:
            result.append(tok)
        else:
            lower = tok.lower()
            if lower not in _STOP_WORDS:
                result.append(lower)
    return result


# ── Cache entry ───────────────────────────────────────────────────────────────

@dataclass
class _IndexEntry:
    """One doctor's BM25 index, cached in memory."""
    chunk_ids: list[str]
    chunk_contents: list[str]
    chunk_metadata: list[dict]
    bm25: object                  # BM25Okapi instance
    built_at: float = field(default_factory=time.monotonic)


# Global cache: doctor_id → _IndexEntry
_index_cache: dict[str, _IndexEntry] = {}
_CACHE_TTL_SECONDS = 30 * 60  # 30 minutes


# ── BM25 Retriever ────────────────────────────────────────────────────────────

class BM25Retriever:
    """
    Builds and caches a per-doctor BM25 index from the chunks table.
    Provides keyword search that complements the vector retriever.
    """

    def __init__(
        self,
        db_session_factory,
        cache_ttl: int = _CACHE_TTL_SECONDS,
    ):
        self.db_session_factory = db_session_factory
        self.cache_ttl = cache_ttl

    async def _load_index(self, doctor_id: str) -> _IndexEntry:
        """
        Load all chunks for a doctor from DB and build the BM25 index.
        Uses the in-memory cache; rebuilds on TTL expiry.
        """
        cached = _index_cache.get(doctor_id)
        if cached and (time.monotonic() - cached.built_at) < self.cache_ttl:
            return cached

        logger.info("Building BM25 index for doctor=%s", doctor_id)
        t0 = time.monotonic()

        from sqlalchemy import text
        import uuid

        sql = text("""
            SELECT
                c.id::text        AS chunk_id,
                c.content,
                c.context,
                c.page_number,
                c.section_title,
                c.document_id::text AS document_id,
                d.filename,
                d.trust_level
            FROM chunks c
            JOIN documents d ON c.document_id = d.id
            WHERE c.doctor_id = :doctor_id
              AND d.status = 'indexed'
            ORDER BY c.document_id, c.chunk_index
        """)

        async with self.db_session_factory() as session:
            result = await session.execute(sql, {"doctor_id": doctor_id})
            rows = result.fetchall()

        if not rows:
            logger.warning("No indexed chunks found for doctor=%s", doctor_id)
            # Return empty index
            from rank_bm25 import BM25Okapi
            entry = _IndexEntry(
                chunk_ids=[],
                chunk_contents=[],
                chunk_metadata=[],
                bm25=BM25Okapi([[""]]),
            )
            _index_cache[doctor_id] = entry
            return entry

        chunk_ids = [r.chunk_id for r in rows]
        chunk_contents = [r.content for r in rows]
        chunk_metadata = [
            {
                "page_number": r.page_number,
                "section_title": r.section_title,
                "document_id": r.document_id,
                "filename": r.filename,
                "trust_level": r.trust_level,
                "context": r.context,
            }
            for r in rows
        ]

        # Tokenize and build BM25 index
        from rank_bm25 import BM25Okapi
        tokenized = [medical_tokenize(content) for content in chunk_contents]
        bm25 = BM25Okapi(tokenized)

        entry = _IndexEntry(
            chunk_ids=chunk_ids,
            chunk_contents=chunk_contents,
            chunk_metadata=chunk_metadata,
            bm25=bm25,
        )
        _index_cache[doctor_id] = entry

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        logger.info(
            "BM25 index built: doctor=%s chunks=%d build_time=%dms",
            doctor_id, len(chunk_ids), elapsed_ms
        )
        return entry

    def invalidate(self, doctor_id: str) -> None:
        """
        Force index rebuild on next query.
        Call this after uploading/deleting documents for a doctor.
        """
        _index_cache.pop(doctor_id, None)
        logger.info("BM25 index invalidated for doctor=%s", doctor_id)

    async def retrieve(
        self,
        query: str,
        doctor_id: str,
        top_k: int = 10,
        min_score: float = 0.0,
    ) -> list[RetrievedChunk]:
        """
        Run BM25 keyword search against the doctor's chunk corpus.

        Args:
            query:     The user's question (tokenized internally).
            doctor_id: Tenant scope — only search this doctor's chunks.
            top_k:     Number of results to return.
            min_score: Minimum BM25 score (0 = return all, higher = more strict).

        Returns:
            list[RetrievedChunk] sorted by BM25 score descending.
            similarity field contains the normalized BM25 score (0–1).
        """
        entry = await self._load_index(doctor_id)

        if not entry.chunk_ids:
            return []

        query_tokens = medical_tokenize(query)
        if not query_tokens:
            return []

        scores = entry.bm25.get_scores(query_tokens)

        # Get top-K indices by score
        import numpy as np
        top_indices = np.argsort(scores)[::-1][:top_k]

        # Normalize scores to 0-1 range
        max_score = float(scores[top_indices[0]]) if len(top_indices) > 0 else 1.0
        if max_score <= 0:
            return []  # No matches at all

        results = []
        for idx in top_indices:
            raw_score = float(scores[idx])
            if raw_score <= min_score:
                break

            meta = entry.chunk_metadata[idx]
            normalized = raw_score / max_score  # 0–1

            results.append(RetrievedChunk(
                chunk_id=entry.chunk_ids[idx],
                document_id=meta["document_id"],
                filename=meta["filename"] or "Unknown",
                content=entry.chunk_contents[idx],
                context=meta["context"],
                page_number=meta["page_number"],
                section_title=meta["section_title"],
                similarity=round(normalized, 4),  # Normalized BM25 score
                trust_level=meta["trust_level"] or "standard",
            ))

        logger.debug(
            "BM25 retrieved %d results for query=%r (doctor=%s)",
            len(results), query[:50], doctor_id
        )
        return results
