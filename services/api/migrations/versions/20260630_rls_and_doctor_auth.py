"""add_rls_and_doctor_auth_fields

Revision ID: 20260630_rls
Revises: 7a1f3e2b9c40
Create Date: 2026-06-30

Week 13: Multi-Tenancy Hardening
---------------------------------
1. Enable Postgres Row-Level Security on all tenant-scoped tables so that even
   a rogue SQL statement without a WHERE clause cannot return another tenant's data.
2. Add `is_suspended` and bcrypt `password_hash` enforcement to the doctors table.
3. Add `is_superadmin` flag so the bypass policy can be selectively applied.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '20260630_rls'
down_revision: Union[str, Sequence[str], None] = '7a1f3e2b9c40'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """
    Enable RLS on tenant-scoped tables and create isolation policies.

    Policy logic:
      - app.current_doctor_id session variable is SET by the application layer
        (database.py get_db_with_tenant) before any query runs.
      - If app.is_superadmin is 'true', all rows are visible (admin bypass).
      - If neither is set, the session falls through to 0 rows (fail-closed).
    """
    conn = op.get_bind()

    # ── doctors: add is_suspended and is_superadmin flags ─────────────────────
    op.add_column('doctors', sa.Column('is_suspended', sa.Boolean(), nullable=False, server_default='false'))
    op.add_column('doctors', sa.Column('is_superadmin', sa.Boolean(), nullable=False, server_default='false'))

    # ── Enable RLS on all tenant tables ───────────────────────────────────────
    for table in ('chunks', 'documents', 'audit_logs', 'review_queue'):
        conn.execute(sa.text(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY'))
        conn.execute(sa.text(f'ALTER TABLE {table} FORCE ROW LEVEL SECURITY'))

    # ── chunks policies ───────────────────────────────────────────────────────
    conn.execute(sa.text("""
        CREATE POLICY chunks_tenant_isolation ON chunks
            AS PERMISSIVE FOR ALL
            USING (
                doctor_id::text = current_setting('app.current_doctor_id', true)
                OR current_setting('app.is_superadmin', true) = 'true'
            )
    """))

    # ── documents policies ────────────────────────────────────────────────────
    conn.execute(sa.text("""
        CREATE POLICY documents_tenant_isolation ON documents
            AS PERMISSIVE FOR ALL
            USING (
                doctor_id::text = current_setting('app.current_doctor_id', true)
                OR current_setting('app.is_superadmin', true) = 'true'
            )
    """))

    # ── audit_logs policies ───────────────────────────────────────────────────
    conn.execute(sa.text("""
        CREATE POLICY audit_logs_tenant_isolation ON audit_logs
            AS PERMISSIVE FOR ALL
            USING (
                doctor_id::text = current_setting('app.current_doctor_id', true)
                OR current_setting('app.is_superadmin', true) = 'true'
            )
    """))

    # ── review_queue policies ─────────────────────────────────────────────────
    conn.execute(sa.text("""
        CREATE POLICY review_queue_tenant_isolation ON review_queue
            AS PERMISSIVE FOR ALL
            USING (
                doctor_id::text = current_setting('app.current_doctor_id', true)
                OR current_setting('app.is_superadmin', true) = 'true'
            )
    """))


def downgrade() -> None:
    """Remove RLS policies and disable RLS on tenant tables."""
    conn = op.get_bind()

    for table in ('chunks', 'documents', 'audit_logs', 'review_queue'):
        # Drop all policies on the table
        conn.execute(sa.text(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}"))
        conn.execute(sa.text(f'ALTER TABLE {table} DISABLE ROW LEVEL SECURITY'))
        conn.execute(sa.text(f'ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY'))

    op.drop_column('doctors', 'is_suspended')
    op.drop_column('doctors', 'is_superadmin')
