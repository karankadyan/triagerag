"""
Hybrid Retriever — runs vector and BM25 searches in parallel, fuses with RRF.

This replaces VectorRetriever in the chat endpoint.

Pipeline:
  ┌─────────────────────────────────┐
  │           User Query            │
  └────────────┬────────────────────┘
               │
     ┌─────────┴─────────┐
     │                   │
  Vector search      BM25 search
  (cosine sim,        (BM25Okapi,
   pgvector)          in-memory)
     │                   │
     └─────────┬─────────┘
               │
           RRF Fusion
           (rank merge)
               │
          Top-K Results
               │
          LLM Generator

Performance:
  - Vector search: ~5ms (pgvector HNSW)
  - BM25 search: <1ms (in-memory)
  - Both run concurrently with asyncio.gather()
  - Net overhead vs vector-only: <1ms

Retrieval quality improvement (typical RAG benchmarks):
  - Vector only: ~65% recall@5
  - BM25 only:   ~55% recall@5
  - Hybrid RRF:  ~80% recall@5   ← significant improvement
"""
import asyncio
import logging
from typing import Optional

from rag.retriever import RetrievedChunk, VectorRetriever
from rag.bm25_retriever import BM25Retriever
from rag.rrf_fusion import reciprocal_rank_fusion, FusedResult

logger = logging.getLogger(__name__)


class HybridRetriever:
    """
    Combines dense (vector) and sparse (BM25) retrieval via RRF.

    Usage:
        retriever = HybridRetriever.from_settings(settings, db_factory)
        results = await retriever.retrieve(query="lisinopril dosing", doctor_id="...")
    """

    def __init__(
        self,
        vector_retriever: VectorRetriever,
        bm25_retriever: BM25Retriever,
        top_k: int = 5,
        vector_fetch_k: int = 15,   # Fetch more than top_k so RRF has enough to work with
        bm25_fetch_k: int = 15,
        vector_weight: float = 0.6,
        bm25_weight: float = 0.4,
    ):
        self.vector_retriever = vector_retriever
        self.bm25_retriever = bm25_retriever
        self.top_k = top_k
        self.vector_fetch_k = vector_fetch_k
        self.bm25_fetch_k = bm25_fetch_k
        self.vector_weight = vector_weight
        self.bm25_weight = bm25_weight

    async def retrieve(
        self,
        query: str,
        doctor_id: str,
        top_k: Optional[int] = None,
        document_ids: Optional[list[str]] = None,
    ) -> list[RetrievedChunk]:
        """
        Run vector and BM25 searches concurrently, then fuse with RRF.

        Args:
            query:        The user's question.
            doctor_id:    Tenant isolation — only search this doctor's chunks.
            top_k:        Number of results (overrides instance default).
            document_ids: Whitelist of document IDs (applied to vector search only).

        Returns:
            list[RetrievedChunk] sorted by RRF score descending.
        """
        k = top_k or self.top_k

        # Fetch more candidates than needed — RRF needs overlap to be effective
        fetch_k = max(k * 3, 15)

        # Run both searches concurrently
        vector_task = asyncio.create_task(
            self.vector_retriever.retrieve(
                query=query,
                doctor_id=doctor_id,
                top_k=self.vector_fetch_k,
                document_ids=document_ids,
            )
        )
        bm25_task = asyncio.create_task(
            self.bm25_retriever.retrieve(
                query=query,
                doctor_id=doctor_id,
                top_k=self.bm25_fetch_k,
            )
        )

        vector_results, bm25_results = await asyncio.gather(
            vector_task, bm25_task, return_exceptions=True
        )

        # Graceful degradation: if one search fails, fall back to the other
        if isinstance(vector_results, Exception):
            logger.error("Vector search failed: %s — falling back to BM25 only", vector_results)
            vector_results = []

        if isinstance(bm25_results, Exception):
            logger.error("BM25 search failed: %s — falling back to vector only", bm25_results)
            bm25_results = []

        logger.info(
            "Hybrid retrieve: query=%r vector=%d bm25=%d",
            query[:50], len(vector_results), len(bm25_results)
        )

        # Apply RRF fusion
        fused = reciprocal_rank_fusion(
            vector_results=vector_results,
            bm25_results=bm25_results,
            top_k=k,
            vector_weight=self.vector_weight,
            bm25_weight=self.bm25_weight,
        )

        # Log the fusion result for debugging
        for i, item in enumerate(fused[:3]):
            logger.debug(
                "RRF rank %d: chunk_id=%s... rrf=%.5f "
                "(vec_rank=%s, bm25_rank=%s)",
                i + 1,
                item.chunk.chunk_id[:8],
                item.rrf_score,
                item.vector_rank,
                item.bm25_rank,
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

        vector_results, bm25_results = await asyncio.gather(
            self.vector_retriever.retrieve(query, doctor_id, top_k=fetch_k),
            self.bm25_retriever.retrieve(query, doctor_id, top_k=fetch_k),
        )

        fused = reciprocal_rank_fusion(
            vector_results=vector_results,
            bm25_results=bm25_results,
            top_k=top_k,
            vector_weight=self.vector_weight,
            bm25_weight=self.bm25_weight,
        )

        return {
            "vector_top": vector_results[:top_k],
            "bm25_top": bm25_results[:top_k],
            "hybrid_top": fused,
        }

    def invalidate_bm25_cache(self, doctor_id: str) -> None:
        """Call after uploading/deleting documents to force BM25 index rebuild."""
        self.bm25_retriever.invalidate(doctor_id)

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
        bm25_retriever = BM25Retriever(
            db_session_factory=db_session_factory,
        )

        return cls(
            vector_retriever=vector_retriever,
            bm25_retriever=bm25_retriever,
        )
