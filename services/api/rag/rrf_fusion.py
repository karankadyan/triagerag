"""
Reciprocal Rank Fusion (RRF) — combines multiple ranked result lists.

Algorithm (Cormack et al., 2009):
  For each document d across all ranked lists L:
    score(d) = Σ 1 / (k + rank_i(d))

  where:
    k    = 60 (standard constant — dampens the impact of very high ranks)
    rank = 1-indexed position in the ranked list

Why 60?
  The k=60 constant was empirically chosen by Cormack et al. (2009) through
  experiments on TREC data. It prevents a rank-1 result from dominating too
  heavily over rank-2. For medical retrieval we keep k=60 (standard).

Why not just average scores?
  Vector similarity (cosine, 0–1) and FTS ts_rank_cd scores are on completely
  different scales. Averaging them directly would either over-weight or
  under-weight one method. RRF uses only *rank positions*, not raw scores —
  so it's scale-invariant and works regardless of the scoring function.

Example:
  Vector results: [A (rank 1), B (rank 2), C (rank 3)]
  FTS results:    [B (rank 1), C (rank 2), A (rank 3)]

  RRF scores:
    A: 1/(60+1) + 1/(60+3) = 0.01639 + 0.01563 = 0.03202
    B: 1/(60+2) + 1/(60+1) = 0.01613 + 0.01639 = 0.03252  ← wins
    C: 1/(60+3) + 1/(60+2) = 0.01563 + 0.01613 = 0.03175

  B wins because it ranked well in *both* lists — exactly what we want.

Week 15 change: renamed bm25_rank / bm25_score → fts_rank / fts_score
  (PostgresFTSRetriever replaced BM25Retriever — same RRF logic, new names)
"""
from dataclasses import dataclass
from typing import Optional

from rag.retriever import RetrievedChunk


RRF_K = 60  # Standard RRF constant (Cormack et al., 2009)

# Week 10 (Issue 13): Trust-level score multipliers.
# Applied POST-fusion so they re-rank without distorting individual RRF contributions.
# Values are intentionally modest — trust_level is a tiebreaker, not a trump card.
TRUST_MULTIPLIERS: dict[str, float] = {
    "primary": 1.3,        # Doctor-designated primary references
    "standard": 1.0,       # Default — no change
    "supplementary": 0.8,  # Background reading, lower authority
}

@dataclass
class FusedResult:
    """A document with its RRF fusion score and source rankings."""
    chunk: RetrievedChunk
    rrf_score: float
    vector_rank: Optional[int]   # 1-indexed rank in vector results (None if not present)
    fts_rank: Optional[int]      # 1-indexed rank in FTS results (None if not present) [Week 15: was bm25_rank]
    vector_similarity: Optional[float]  # Original cosine similarity
    fts_score: Optional[float]          # Normalized FTS score [Week 15: was bm25_score]

    def to_retrieved_chunk(self) -> RetrievedChunk:
        """
        Convert back to RetrievedChunk for use in the existing pipeline.
        Uses the RRF score as the similarity field (for display purposes).
        """
        result = RetrievedChunk(
            chunk_id=self.chunk.chunk_id,
            document_id=self.chunk.document_id,
            filename=self.chunk.filename,
            content=self.chunk.content,
            context=self.chunk.context,
            page_number=self.chunk.page_number,
            section_title=self.chunk.section_title,
            similarity=round(self.rrf_score, 6),
            trust_level=self.chunk.trust_level,
        )
        return result


def reciprocal_rank_fusion(
    vector_results: list[RetrievedChunk],
    fts_results: list[RetrievedChunk],
    top_k: int = 5,
    k: int = RRF_K,
    vector_weight: float = 0.6,   # Slightly favour semantic search in medical domain
    fts_weight: float = 0.4,
) -> list[FusedResult]:
    """
    Merge two ranked result lists using Reciprocal Rank Fusion.

    Args:
        vector_results: Chunks ranked by cosine similarity (dense retrieval).
        fts_results:    Chunks ranked by ts_rank_cd (Postgres FTS). [Week 15: was bm25_results]
        top_k:          Number of results to return.
        k:              RRF constant (default 60, per Cormack 2009).
        vector_weight:  Multiplier applied to vector RRF contribution.
        fts_weight:     Multiplier applied to FTS RRF contribution. [Week 15: was bm25_weight]

    Returns:
        list[FusedResult] sorted by RRF score descending, length ≤ top_k.
    """
    # Build chunk_id → score accumulator
    scores: dict[str, float] = {}
    vector_rank_map: dict[str, int] = {}
    fts_rank_map: dict[str, int] = {}
    vector_sim_map: dict[str, float] = {}
    fts_sim_map: dict[str, float] = {}

    # Build a unified lookup of chunk_id → RetrievedChunk
    all_chunks: dict[str, RetrievedChunk] = {}

    # ── Vector contributions ───────────────────────────────────────────────────
    for rank_0, chunk in enumerate(vector_results):
        rank_1 = rank_0 + 1  # 1-indexed
        cid = chunk.chunk_id
        rrf_contribution = vector_weight * (1.0 / (k + rank_1))
        scores[cid] = scores.get(cid, 0.0) + rrf_contribution
        vector_rank_map[cid] = rank_1
        vector_sim_map[cid] = chunk.similarity
        all_chunks[cid] = chunk

    # ── FTS contributions ─────────────────────────────────────────────────────
    for rank_0, chunk in enumerate(fts_results):
        rank_1 = rank_0 + 1  # 1-indexed
        cid = chunk.chunk_id
        rrf_contribution = fts_weight * (1.0 / (k + rank_1))
        scores[cid] = scores.get(cid, 0.0) + rrf_contribution
        fts_rank_map[cid] = rank_1
        fts_sim_map[cid] = chunk.similarity
        if cid not in all_chunks:
            all_chunks[cid] = chunk

    # ── Sort by RRF score, with trust-level multiplier (Issue 13) ─────────────
    # Multiply each chunk's accumulated RRF score by its trust_level multiplier.
    # This re-ranks so that primary-source chunks surface above supplementary ones
    # when their base RRF scores are close.
    def effective_score(cid: str) -> float:
        base_score = scores[cid]
        trust = all_chunks[cid].trust_level or "standard"
        multiplier = TRUST_MULTIPLIERS.get(trust, 1.0)
        return base_score * multiplier

    sorted_ids = sorted(scores.keys(), key=effective_score, reverse=True)

    fused = []
    for cid in sorted_ids[:top_k]:
        chunk = all_chunks[cid]
        fused.append(FusedResult(
            chunk=chunk,
            rrf_score=effective_score(cid),   # Store boosted score for transparency
            vector_rank=vector_rank_map.get(cid),
            fts_rank=fts_rank_map.get(cid),
            vector_similarity=vector_sim_map.get(cid),
            fts_score=fts_sim_map.get(cid),
        ))

    return fused
