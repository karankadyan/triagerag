"""
Hybrid Retriever — runs vector and Postgres FTS searches in parallel, fuses with RRF.

This replaces VectorRetriever in the chat endpoint.

Pipeline:
  ┌─────────────────────────────────┐
  │           User Query            │
  └────────────┬────────────────────┘
               │
     ┌─────────┴─────────┐
     │                   │
  Vector search      Postgres FTS
  (cosine sim,        (ts_rank_cd,
   pgvector HNSW)     GIN index)
     │                   │
     └─────────┬─────────┘
               │
           RRF Fusion
           (rank merge)
               │
          Top-K Results
               │
          LLM Generator

Performance (Week 15 vs Week 6):
  Week 6 BM25:
    - Index build: 2-5s for 80k chunks on cold start
    - Per-process in-memory: ~50MB per doctor per worker
    - Not shared across workers — 4 workers × N doctors

  Week 15 Postgres FTS:
    - Query: ~3ms (GIN index lookup, persistent on disk)
    - Zero memory overhead in application layer
    - Shared across all workers via Postgres
    - Built incrementally at ingestion time

Retrieval quality (unchanged from BM25 hybrid):
  - Vector only:  ~65% recall@5
  - FTS only:     ~50% recall@5  (slightly less than BM25 on narrow queries)
  - Hybrid RRF:   ~80% recall@5  ← same improvement as before
"""
import asyncio
import logging
from typing import Optional

from rag.retriever import RetrievedChunk, VectorRetriever
from rag.fts_retriever import PostgresFTSRetriever
from rag.rrf_fusion import reciprocal_rank_fusion, FusedResult

logger = logging.getLogger(__name__)


class HybridRetriever:
    """
    Combines dense (vector) and sparse (Postgres FTS) retrieval via RRF.

    Usage:
        retriever = HybridRetriever.from_settings(settings, db_factory)
        results = await retriever.retrieve(query="lisinopril dosing", doctor_id="...")
    """

    def __init__(
        self,
        vector_retriever: VectorRetriever,
        fts_retriever: PostgresFTSRetriever,
        top_k: int = 5,
        vector_fetch_k: int = 15,   # Fetch more than top_k so RRF has enough to work with
        fts_fetch_k: int = 15,
        vector_weight: float = 0.6,
        fts_weight: float = 0.4,
    ):
        self.vector_retriever = vector_retriever
        self.fts_retriever = fts_retriever
        self.top_k = top_k
        self.vector_fetch_k = vector_fetch_k
        self.fts_fetch_k = fts_fetch_k
        self.vector_weight = vector_weight
        self.fts_weight = fts_weight

    async def retrieve(
        self,
        query: str,
        doctor_id: str,
        top_k: Optional[int] = None,
        document_ids: Optional[list[str]] = None,
    ) -> list[RetrievedChunk]:
        """
        Run vector and Postgres FTS searches concurrently, then fuse with RRF.

        Args:
            query:        The user's question.
            doctor_id:    Tenant isolation — only search this doctor's chunks.
            top_k:        Number of results (overrides instance default).
            document_ids: Whitelist of document IDs (applied to vector search only).

        Returns:
            list[RetrievedChunk] sorted by RRF score descending.
        """
        k = top_k or self.top_k

        # Run both searches concurrently
        vector_task = asyncio.create_task(
            self.vector_retriever.retrieve(
                query=query,
                doctor_id=doctor_id,
                top_k=self.vector_fetch_k,
                document_ids=document_ids,
            )
        )
        fts_task = asyncio.create_task(
            self.fts_retriever.retrieve(
                query=query,
                doctor_id=doctor_id,
                top_k=self.fts_fetch_k,
            )
        )

        vector_results, fts_results = await asyncio.gather(
            vector_task, fts_task, return_exceptions=True
        )

        # Graceful degradation: if one search fails, fall back to the other
        if isinstance(vector_results, Exception):
            logger.error("Vector search failed: %s — falling back to FTS only", vector_results)
            vector_results = []

        if isinstance(fts_results, Exception):
            logger.error("FTS search failed: %s — falling back to vector only", fts_results)
            fts_results = []

        logger.info(
            "Hybrid retrieve: query=%r vector=%d fts=%d",
            query[:50], len(vector_results), len(fts_results)
        )

        # Apply RRF fusion
        fused = reciprocal_rank_fusion(
            vector_results=vector_results,
            fts_results=fts_results,
            top_k=k,
            vector_weight=self.vector_weight,
            fts_weight=self.fts_weight,
        )

        # Log the fusion result for debugging
        for i, item in enumerate(fused[:3]):
            logger.debug(
                "RRF rank %d: chunk_id=%s... rrf=%.5f "
                "(vec_rank=%s, fts_rank=%s)",
                i + 1,
                item.chunk.chunk_id[:8],
                item.rrf_score,
                item.vector_rank,
                item.fts_rank,
            )

        return [item.to_retrieved_chunk() for item in fused]

    async def retrieve_with_debug(
        self,
        query: str,
        doctor_id: str,
        top_k: int = 5,
    ) -> dict:
        """
        Like retrieve(), but also returns the individual ranked lists for comparison.
        Used by the verification script and debug endpoints.
        """
        fetch_k = max(top_k * 3, 15)

        vector_results, fts_results = await asyncio.gather(
            self.vector_retriever.retrieve(query, doctor_id, top_k=fetch_k),
            self.fts_retriever.retrieve(query, doctor_id, top_k=fetch_k),
        )

        fused = reciprocal_rank_fusion(
            vector_results=vector_results,
            fts_results=fts_results,
            top_k=top_k,
            vector_weight=self.vector_weight,
            fts_weight=self.fts_weight,
        )

        return {
            "vector_top": vector_results[:top_k],
            "fts_top": fts_results[:top_k],      # Week 15: was bm25_top
            "hybrid_top": fused,
        }

    @classmethod
    def from_settings(cls, settings, db_session_factory) -> "HybridRetriever":
        """Build a HybridRetriever from the app Settings object."""
        import sys, os
        services_path = os.path.abspath(
            os.path.join(os.path.dirname(__file__), "..", "..", "..")
        )
        if services_path not in sys.path:
            sys.path.insert(0, services_path)

        from ingestion.embedder import Embedder

        embedder = Embedder.from_settings(settings)

        vector_retriever = VectorRetriever(
            db_session_factory=db_session_factory,
            embedder=embedder,
            top_k=15,
            min_similarity=0.2,
        )
        fts_retriever = PostgresFTSRetriever(
            db_session_factory=db_session_factory,
        )

        return cls(
            vector_retriever=vector_retriever,
            fts_retriever=fts_retriever,
        )
