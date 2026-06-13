"""
Vector Retriever — fetches the top-K most relevant chunks for a query.

This is the core retrieval layer used by the chat endpoint.
Uses pgvector's cosine distance (<=> operator) directly in SQL for performance.

Week 5: basic vector-only retrieval
Week 6: this gets replaced by the hybrid (vector + BM25 + RRF) retriever
"""
import logging
import uuid
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class RetrievedChunk:
    """A single retrieved chunk with its relevance score."""
    chunk_id: str
    document_id: str
    filename: str
    content: str
    context: Optional[str]
    page_number: Optional[int]
    section_title: Optional[str]
    similarity: float  # 0–1, higher = more similar
    trust_level: str

    def citation(self) -> str:
        """Format a citation string for use in the LLM prompt."""
        parts = [f"[{self.filename}"]
        if self.page_number:
            parts.append(f" p.{self.page_number}")
        if self.section_title:
            parts.append(f" § {self.section_title}")
        parts.append(f" (similarity: {self.similarity:.2f})]")
        return "".join(parts)

    def full_text(self) -> str:
        """
        Returns the text to inject into the LLM prompt.
        If context is available, prepends it so the LLM has more signal.
        """
        if self.context:
            return f"Context: {self.context}\n\nContent: {self.content}"
        return self.content


class VectorRetriever:
    """
    Retrieves top-K chunks from pgvector using cosine similarity.

    All queries are scoped to a specific doctor_id to enforce tenant isolation.
    """

    def __init__(
        self,
        db_session_factory,
        embedder,
        top_k: int = 5,
        min_similarity: float = 0.3,  # Discard very weak matches
    ):
        self.db_session_factory = db_session_factory
        self.embedder = embedder
        self.top_k = top_k
        self.min_similarity = min_similarity

    async def retrieve(
        self,
        query: str,
        doctor_id: str,
        top_k: Optional[int] = None,
        document_ids: Optional[list[str]] = None,
    ) -> list[RetrievedChunk]:
        """
        Find the most relevant chunks for a given query.

        Args:
            query:        The user's question.
            doctor_id:    Tenant isolation — only search this doctor's chunks.
            top_k:        Number of results (overrides instance default).
            document_ids: Optional whitelist of document IDs to search within.

        Returns:
            list[RetrievedChunk] sorted by similarity descending.
        """
        from sqlalchemy import text

        k = top_k or self.top_k

        # Embed the query
        try:
            query_vector = self.embedder.embed_query(query)
        except Exception as e:
            logger.error("Failed to embed query: %s", e)
            raise

        # Build the SQL — filter by doctor_id always, optionally by document_ids
        base_sql = """
            SELECT
                c.id          AS chunk_id,
                c.content,
                c.context,
                c.page_number,
                c.section_title,
                c.document_id,
                d.filename,
                d.trust_level,
                1 - (c.embedding <=> CAST(:query_vec AS vector)) AS similarity
            FROM chunks c
            JOIN documents d ON c.document_id = d.id
            WHERE c.doctor_id = :doctor_id
              AND d.status = 'indexed'
        """

        params: dict = {
            "query_vec": str(query_vector),
            "doctor_id": doctor_id,
        }

        if document_ids:
            placeholders = ", ".join(f":doc_{i}" for i in range(len(document_ids)))
            base_sql += f"  AND c.document_id IN ({placeholders})\n"
            for i, did in enumerate(document_ids):
                params[f"doc_{i}"] = did

        base_sql += """
            ORDER BY c.embedding <=> CAST(:query_vec AS vector)
            LIMIT :limit
        """
        params["limit"] = k

        async with self.db_session_factory() as session:
            result = await session.execute(text(base_sql), params)
            rows = result.fetchall()

        chunks = [
            RetrievedChunk(
                chunk_id=str(row.chunk_id),
                document_id=str(row.document_id),
                filename=row.filename or "Unknown document",
                content=row.content,
                context=row.context,
                page_number=row.page_number,
                section_title=row.section_title,
                similarity=round(float(row.similarity), 4),
                trust_level=row.trust_level or "standard",
            )
            for row in rows
            if float(row.similarity) >= self.min_similarity
        ]

        logger.info(
            "Retrieved %d chunks for query=%r (doctor=%s, min_sim=%.2f)",
            len(chunks), query[:50], doctor_id, self.min_similarity
        )
        return chunks
