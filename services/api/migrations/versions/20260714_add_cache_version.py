"""add_cache_version_to_doctors

Revision ID: 20260714_cache_version
Revises: 20260714_tsvector
Create Date: 2026-07-14

Week 15: Cache Versioning (upgrade.md Issue 9)
------------------------------------------------
Adds `cache_version INT DEFAULT 0` to the doctors table.

This integer is incremented atomically whenever the doctor mutates their
knowledge base (upload, delete, or review-queue correction). The semantic
cache key includes `cache_version`, so any KB change instantly invalidates
the entire namespace for that doctor without needing to enumerate and delete
individual cache entries.

Before this fix:
  - Cache key: f"semantic:{doctor_id}:{query_hash}"
  - Cache was NOT invalidated when docs were uploaded → stale answers

After this fix:
  - Cache key: f"semantic:{doctor_id}:v{cache_version}:{query_hash}"
  - Uploading/deleting a doc runs: UPDATE doctors SET cache_version = cache_version + 1
  - All old cache keys become orphaned (TTL will clean them up)
  - No need for SCAN + batch DELETE
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '20260714_cache_version'
down_revision: Union[str, Sequence[str], None] = '20260714_tsvector'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'doctors',
        sa.Column(
            'cache_version',
            sa.Integer(),
            nullable=False,
            server_default='0',
            comment='Incremented on KB change to invalidate semantic cache namespace',
        )
    )


def downgrade() -> None:
    op.drop_column('doctors', 'cache_version')
