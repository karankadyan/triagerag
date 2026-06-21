"""add unique constraint document_id chunk_index

Revision ID: 7a1f3e2b9c40
Revises: bca3b624521f
Create Date: 2026-06-21 14:00:00.000000

Fixes: upgrade.md Issue 11 — non-idempotent Celery ingestion.
A retried ingestion task previously could insert duplicate chunks for the same
document, silently corrupting RRF rankings. Adding UNIQUE(document_id, chunk_index)
makes re-running the ingestion pipeline safe via ON CONFLICT DO UPDATE.
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7a1f3e2b9c40'
down_revision: Union[str, Sequence[str], None] = 'bca3b624521f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add UNIQUE(document_id, chunk_index) to chunks table."""
    # Remove any existing duplicates first (safety guard for dev environments)
    # This finds and deletes all but the latest chunk for each (document_id, chunk_index) pair
    op.execute("""
        DELETE FROM chunks
        WHERE id NOT IN (
            SELECT DISTINCT ON (document_id, chunk_index) id
            FROM chunks
            ORDER BY document_id, chunk_index, created_at DESC
        )
    """)

    # Now add the unique constraint
    op.create_unique_constraint(
        'uq_chunks_document_id_chunk_index',
        'chunks',
        ['document_id', 'chunk_index']
    )


def downgrade() -> None:
    """Remove the unique constraint."""
    op.drop_constraint(
        'uq_chunks_document_id_chunk_index',
        'chunks',
        type_='unique'
    )
