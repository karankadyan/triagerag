"""add_tsvector_to_chunks

Revision ID: 20260714_tsvector
Revises: 20260707_trace_id
Create Date: 2026-07-14

Week 15: Persistent Hybrid Search
------------------------------------
Replaces the in-memory BM25 index (rebuilt on every query) with a Postgres
`tsvector` GENERATED column + GIN index.

Benefits:
  - Zero per-query CPU cost for BM25 rebuilding (was O(corpus_size))
  - Incremental: updated atomically at INSERT time, no scheduled rebuild
  - Survives server restarts, cross-worker consistent (shared Postgres)
  - `ts_rank_cd` scoring comparable to BM25 for medical terminology

The column is GENERATED ALWAYS — Postgres computes it automatically on
INSERT/UPDATE from the `content` column. No application-level updates needed.
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import TSVECTOR

revision: str = '20260714_tsvector'
down_revision: Union[str, Sequence[str], None] = '20260707_trace_id'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add the generated tsvector column
    # GENERATED ALWAYS AS ... STORED means Postgres maintains it automatically
    op.execute("""
        ALTER TABLE chunks
        ADD COLUMN IF NOT EXISTS ts_content tsvector
            GENERATED ALWAYS AS (
                to_tsvector('english', coalesce(content, ''))
            ) STORED
    """)

    # GIN index — optimal for tsvector containment (@@ operator)
    # Compared to GiST: GIN is larger but much faster at query time
    op.execute("""
        CREATE INDEX IF NOT EXISTS idx_chunks_ts_content
        ON chunks USING gin(ts_content)
    """)

    # Partial index for only indexed documents (avoids scanning draft chunks)
    # This index is used by the FTS retriever's WHERE doctor_id = $1 clause
    op.execute("""
        CREATE INDEX IF NOT EXISTS idx_chunks_ts_doctor
        ON chunks USING gin(ts_content)
        WHERE doctor_id IS NOT NULL
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_chunks_ts_doctor")
    op.execute("DROP INDEX IF EXISTS idx_chunks_ts_content")
    op.execute("ALTER TABLE chunks DROP COLUMN IF EXISTS ts_content")
