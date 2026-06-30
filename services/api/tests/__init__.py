"""
Week 13 — Cross-Tenant Penetration Tests
==========================================
Tests that Postgres Row-Level Security is correctly enforced.

All tests run against a live database (localhost:5432/medical_rag).
They create two isolated doctors, insert data for Doctor A, then verify
Doctor B cannot read Doctor A's data even without WHERE filters.

Run:
    cd services/api
    .venv/bin/pytest tests/test_tenant_isolation.py -v
"""
import asyncio
import uuid
import pytest
import pytest_asyncio

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession


# ── Pytest Async Config ───────────────────────────────────────────────────────
pytest_plugins = ("pytest_asyncio",)


@pytest.fixture(scope="session")
def event_loop():
    """Use a single event loop for the whole test session."""
    import asyncio
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _create_test_doctor(session: AsyncSession, label: str) -> uuid.UUID:
    """Create a test doctor and return their ID."""
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from models.doctor import Doctor
    doc = Doctor(
        email=f"test-doctor-{label}@example.com",
        name=f"Test Doctor {label}",
        slug=f"test-doctor-{label}-{uuid.uuid4().hex[:6]}",
        password_hash="not-a-real-hash-test-only",
    )
    session.add(doc)
    await session.flush()
    return doc.id


async def _insert_test_chunk(session: AsyncSession, doctor_id: uuid.UUID) -> uuid.UUID:
    """Insert a chunk belonging to doctor_id and return the chunk id."""
    chunk_id = uuid.uuid4()
    await session.execute(text("""
        INSERT INTO chunks (id, doctor_id, document_id, chunk_index, content, filename)
        SELECT :chunk_id, :doctor_id, doc.id, 0, 'test content', 'test.pdf'
        FROM documents doc WHERE doc.doctor_id = :doctor_id LIMIT 1
    """), {"chunk_id": chunk_id, "doctor_id": str(doctor_id)})
    return chunk_id


async def _insert_test_document(session: AsyncSession, doctor_id: uuid.UUID) -> uuid.UUID:
    """Insert a document belonging to doctor_id and return the document id."""
    doc_id = uuid.uuid4()
    await session.execute(text("""
        INSERT INTO documents (id, doctor_id, filename, file_path, status)
        VALUES (:id, :doctor_id, 'test.pdf', '/tmp/test.pdf', 'ready')
    """), {"id": str(doc_id), "doctor_id": str(doctor_id)})
    return doc_id


# ── Tests ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_rls_document_isolation():
    """
    Doctor B cannot see Doctor A's documents even with no WHERE clause.
    RLS enforces this at the Postgres engine level.
    """
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import get_db_superadmin, get_db_with_tenant
    from models.document import Document

    # Step 1: Create two doctors and a document for Doctor A
    async with get_db_superadmin() as session:
        doctor_a_id = await _create_test_doctor(session, "A")
        doctor_b_id = await _create_test_doctor(session, "B")
        doc_a_id = await _insert_test_document(session, doctor_a_id)

    # Step 2: Doctor B queries documents — should see NOTHING (RLS filters)
    async with get_db_with_tenant(doctor_b_id) as session:
        result = await session.execute(
            select(Document).where(Document.id == doc_a_id)
        )
        row = result.scalar_one_or_none()

    assert row is None, (
        f"SECURITY FAILURE: Doctor B ({doctor_b_id}) can read "
        f"Doctor A's document ({doc_a_id}). RLS is NOT working!"
    )

    # Cleanup
    async with get_db_superadmin() as session:
        await session.execute(text("DELETE FROM documents WHERE id = :id"), {"id": str(doc_a_id)})
        await session.execute(text("DELETE FROM doctors WHERE id IN (:a, :b)"), {"a": str(doctor_a_id), "b": str(doctor_b_id)})

    print(f"\n✅ Document isolation: Doctor B saw 0 rows from Doctor A's documents")


@pytest.mark.asyncio
async def test_rls_audit_log_isolation():
    """
    Doctor B cannot see Doctor A's audit logs.
    """
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import get_db_superadmin, get_db_with_tenant
    from models.audit_log import AuditLog

    async with get_db_superadmin() as session:
        doctor_a_id = await _create_test_doctor(session, "C")
        doctor_b_id = await _create_test_doctor(session, "D")
        # Insert audit log for Doctor A
        audit_id = uuid.uuid4()
        await session.execute(text("""
            INSERT INTO audit_logs (id, doctor_id, raw_query, answer, latency_ms)
            VALUES (:id, :doctor_id, 'test query', 'test answer', 100)
        """), {"id": str(audit_id), "doctor_id": str(doctor_a_id)})

    # Doctor B queries audit_logs — should see NOTHING
    async with get_db_with_tenant(doctor_b_id) as session:
        result = await session.execute(
            select(AuditLog).where(AuditLog.id == audit_id)
        )
        row = result.scalar_one_or_none()

    assert row is None, (
        f"SECURITY FAILURE: Doctor B can read Doctor A's audit log. RLS NOT working!"
    )

    # Cleanup
    async with get_db_superadmin() as session:
        await session.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": str(audit_id)})
        await session.execute(text("DELETE FROM doctors WHERE id IN (:a, :b)"), {"a": str(doctor_a_id), "b": str(doctor_b_id)})

    print(f"\n✅ Audit log isolation: Doctor B saw 0 rows from Doctor A's audit_logs")


@pytest.mark.asyncio
async def test_rls_no_session_var_returns_empty():
    """
    Without app.current_doctor_id set, RLS returns 0 rows from ALL tables.
    This is the fail-closed safety net.
    """
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import get_db_superadmin, AsyncSessionLocal
    from models.document import Document

    # Insert a document via superadmin
    async with get_db_superadmin() as session:
        doctor_id = await _create_test_doctor(session, "E")
        doc_id = await _insert_test_document(session, doctor_id)

    # Query without any session variable — should return 0 rows (fail-closed)
    async with AsyncSessionLocal() as session:
        # Explicitly ensure no session variable is set
        await session.execute(text("SET LOCAL app.current_doctor_id = ''"))
        await session.execute(text("SET LOCAL app.is_superadmin = 'false'"))
        result = await session.execute(select(Document))
        rows = result.scalars().all()
        # Filter to just our test doc to avoid flakiness from other test runs
        matching = [r for r in rows if str(r.id) == str(doc_id)]

    assert matching == [], (
        "SECURITY FAILURE: Document visible without RLS session variable set!"
    )

    # Cleanup
    async with get_db_superadmin() as session:
        await session.execute(text("DELETE FROM documents WHERE id = :id"), {"id": str(doc_id)})
        await session.execute(text("DELETE FROM doctors WHERE id = :id"), {"id": str(doctor_id)})

    print(f"\n✅ Fail-closed: No rows returned when app.current_doctor_id is empty")


@pytest.mark.asyncio
async def test_superadmin_bypass_rls():
    """
    Super-admin session sees rows across all tenants.
    """
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from database import get_db_superadmin
    from models.document import Document

    async with get_db_superadmin() as session:
        doctor_id = await _create_test_doctor(session, "F")
        doc_id = await _insert_test_document(session, doctor_id)

    # Superadmin can read it
    async with get_db_superadmin() as session:
        result = await session.execute(
            select(Document).where(Document.id == doc_id)
        )
        row = result.scalar_one_or_none()

    assert row is not None, "Super-admin should be able to read all tenant data!"

    # Cleanup
    async with get_db_superadmin() as session:
        await session.execute(text("DELETE FROM documents WHERE id = :id"), {"id": str(doc_id)})
        await session.execute(text("DELETE FROM doctors WHERE id = :id"), {"id": str(doctor_id)})

    print(f"\n✅ Superadmin bypass: Admin session can read any tenant's documents")


@pytest.mark.asyncio
async def test_signed_session_id_reject_tampered():
    """
    Tampered anonymous session cookies are detected and rejected.
    """
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)

    from routers.chat import _sign_session_id, _verify_and_extract_session_id

    # Valid token
    session_id = str(uuid.uuid4())
    signed = _sign_session_id(session_id)
    extracted = _verify_and_extract_session_id(signed)
    assert extracted == session_id, "Valid token should decode correctly"

    # Tampered token — change the last char of the HMAC
    tampered = signed[:-1] + ("x" if signed[-1] != "x" else "y")
    extracted_bad = _verify_and_extract_session_id(tampered)
    assert extracted_bad is None, "Tampered token should be rejected!"

    # Completely fake token
    fake = f"{uuid.uuid4()}.fakesig12345678"
    assert _verify_and_extract_session_id(fake) is None, "Fake token should be rejected!"

    print("\n✅ Session HMAC: tampered cookies correctly rejected")
