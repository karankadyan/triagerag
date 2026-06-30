"""
Week 13 — Cross-Tenant Penetration Tests
==========================================
Tests that Postgres Row-Level Security is correctly enforced.

Run:
    cd services/api
    .venv/bin/pytest tests/test_tenant_isolation.py -v
"""
import uuid
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool


def _setup_path():
    import sys, os
    api_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if api_path not in sys.path:
        sys.path.insert(0, api_path)


def _make_admin_session_factory():
    """
    Create a fresh session factory using the SUPERUSER connection + NullPool.
    NullPool prevents inter-test connection reuse which causes 'event loop closed' errors.
    """
    _setup_path()
    from config import get_settings
    s = get_settings()
    engine = create_async_engine(s.database_url, poolclass=NullPool)
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False,
                              autoflush=False, autocommit=False)


def _make_app_session_factory():
    """
    Create a fresh session factory using the APP USER connection + NullPool.
    This is the non-superuser connection where RLS IS enforced.
    """
    _setup_path()
    from config import get_settings
    s = get_settings()
    engine = create_async_engine(s.app_database_url, poolclass=NullPool)
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False,
                              autoflush=False, autocommit=False)


# ── Test helpers ──────────────────────────────────────────────────────────────

async def create_test_doctor(session, label: str) -> uuid.UUID:
    _setup_path()
    from models.doctor import Doctor
    doc = Doctor(
        email=f"pentest-{label}-{uuid.uuid4().hex[:6]}@example.com",
        name=f"PenTest {label}",
        slug=f"pentest-{label}-{uuid.uuid4().hex[:6]}",
        password_hash="not-a-real-hash-test-only",
    )
    session.add(doc)
    await session.flush()
    await session.refresh(doc)
    return doc.id


async def insert_doc(session, doctor_id: uuid.UUID) -> uuid.UUID:
    doc_id = uuid.uuid4()
    await session.execute(text("""
        INSERT INTO documents (id, doctor_id, filename, file_path, file_type, status)
        VALUES (:id, :did, 'test.pdf', '/tmp/test.pdf', 'pdf', 'ready')
    """), {"id": str(doc_id), "did": str(doctor_id)})
    return doc_id


async def insert_audit(session, doctor_id: uuid.UUID) -> uuid.UUID:
    audit_id = uuid.uuid4()
    await session.execute(text("""
        INSERT INTO audit_logs (id, doctor_id, raw_query, latency_ms)
        VALUES (:id, :did, 'test query', 42)
    """), {"id": str(audit_id), "did": str(doctor_id)})
    return audit_id


async def cleanup_docs(session, *doc_ids):
    for doc_id in doc_ids:
        await session.execute(text("DELETE FROM documents WHERE id = :id"), {"id": str(doc_id)})


async def cleanup_audits(session, *audit_ids):
    for aid in audit_ids:
        await session.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": str(aid)})


async def cleanup_doctors(session, *doctor_ids):
    for did in doctor_ids:
        await session.execute(text("DELETE FROM doctors WHERE id = :id"), {"id": str(did)})


# ── Tests ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_rls_document_isolation():
    """Doctor B cannot see Doctor A's documents. RLS enforces at DB engine level."""
    _setup_path()
    from models.document import Document

    admin_sf = _make_admin_session_factory()
    app_sf = _make_app_session_factory()

    # Create doctors and a document for A
    async with admin_sf() as session:
        doctor_a = await create_test_doctor(session, "doc-A")
        doctor_b = await create_test_doctor(session, "doc-B")
        doc_a_id = await insert_doc(session, doctor_a)
        await session.commit()

    # Doctor B queries — should return NOTHING (RLS blocks cross-tenant access)
    async with app_sf() as session:
        did_str = str(doctor_b).replace("'", "")
        await session.execute(text(f"SET LOCAL app.current_doctor_id = '{did_str}'"))
        await session.execute(text("SET LOCAL app.is_superadmin = 'false'"))
        result = await session.execute(select(Document).where(Document.id == doc_a_id))
        row = result.scalar_one_or_none()

    # Cleanup
    async with admin_sf() as session:
        await cleanup_docs(session, doc_a_id)
        await cleanup_doctors(session, doctor_a, doctor_b)
        await session.commit()

    assert row is None, (
        f"🚨 SECURITY FAILURE: Doctor B can read Doctor A's document! RLS not working."
    )
    print(f"\n✅ Document isolation: Doctor B saw 0 rows from Doctor A")


@pytest.mark.asyncio
async def test_rls_audit_log_isolation():
    """Doctor B cannot see Doctor A's audit_logs."""
    _setup_path()
    from models.audit_log import AuditLog

    admin_sf = _make_admin_session_factory()
    app_sf = _make_app_session_factory()

    async with admin_sf() as session:
        doctor_a = await create_test_doctor(session, "audit-A")
        doctor_b = await create_test_doctor(session, "audit-B")
        audit_id = await insert_audit(session, doctor_a)
        await session.commit()

    async with app_sf() as session:
        did_str = str(doctor_b).replace("'", "")
        await session.execute(text(f"SET LOCAL app.current_doctor_id = '{did_str}'"))
        await session.execute(text("SET LOCAL app.is_superadmin = 'false'"))
        result = await session.execute(select(AuditLog).where(AuditLog.id == audit_id))
        row = result.scalar_one_or_none()

    async with admin_sf() as session:
        await cleanup_audits(session, audit_id)
        await cleanup_doctors(session, doctor_a, doctor_b)
        await session.commit()

    assert row is None, "🚨 SECURITY FAILURE: Doctor B can read Doctor A's audit log!"
    print(f"\n✅ Audit log isolation: Doctor B saw 0 rows from Doctor A's audit_logs")


@pytest.mark.asyncio
async def test_rls_fail_closed_no_session_var():
    """Without app.current_doctor_id set, RLS returns 0 rows (fail-closed)."""
    _setup_path()
    from models.document import Document

    admin_sf = _make_admin_session_factory()
    app_sf = _make_app_session_factory()

    async with admin_sf() as session:
        doctor_id = await create_test_doctor(session, "failclosed")
        doc_id = await insert_doc(session, doctor_id)
        await session.commit()

    # Query with empty session var — should return 0 rows
    async with app_sf() as session:
        await session.execute(text("SET LOCAL app.current_doctor_id = ''"))
        await session.execute(text("SET LOCAL app.is_superadmin = 'false'"))
        result = await session.execute(select(Document))
        rows = result.scalars().all()
        matching = [r for r in rows if r.id == doc_id]

    async with admin_sf() as session:
        await cleanup_docs(session, doc_id)
        await cleanup_doctors(session, doctor_id)
        await session.commit()

    assert matching == [], "🚨 SECURITY FAILURE: Data visible without session var!"
    print(f"\n✅ Fail-closed: No rows returned when app.current_doctor_id is empty")


@pytest.mark.asyncio
async def test_superadmin_can_bypass_rls():
    """Super-admin (admin engine = superuser) sees all tenant data."""
    _setup_path()
    from models.document import Document

    admin_sf = _make_admin_session_factory()

    async with admin_sf() as session:
        doctor_id = await create_test_doctor(session, "superadmin")
        doc_id = await insert_doc(session, doctor_id)
        await session.commit()

    # Superuser engine always bypasses RLS
    async with admin_sf() as session:
        result = await session.execute(select(Document).where(Document.id == doc_id))
        row = result.scalar_one_or_none()

    async with admin_sf() as session:
        await cleanup_docs(session, doc_id)
        await cleanup_doctors(session, doctor_id)
        await session.commit()

    assert row is not None, "Super-admin should be able to read all tenant data!"
    print(f"\n✅ Superadmin bypass: Admin session can read any tenant's documents")


@pytest.mark.asyncio
async def test_doctor_can_read_own_data():
    """A doctor CAN read their own data (basic sanity check RLS isn't over-restrictive)."""
    _setup_path()
    from models.document import Document

    admin_sf = _make_admin_session_factory()
    app_sf = _make_app_session_factory()

    async with admin_sf() as session:
        doctor_id = await create_test_doctor(session, "own-data")
        doc_id = await insert_doc(session, doctor_id)
        await session.commit()

    # Doctor queries their own document — should succeed
    async with app_sf() as session:
        did_str = str(doctor_id).replace("'", "")
        await session.execute(text(f"SET LOCAL app.current_doctor_id = '{did_str}'"))
        await session.execute(text("SET LOCAL app.is_superadmin = 'false'"))
        result = await session.execute(select(Document).where(Document.id == doc_id))
        row = result.scalar_one_or_none()

    async with admin_sf() as session:
        await cleanup_docs(session, doc_id)
        await cleanup_doctors(session, doctor_id)
        await session.commit()

    assert row is not None, "Doctor should be able to read their own documents!"
    print(f"\n✅ Own-data access: Doctor can read their own documents")


def test_session_cookie_hmac_signing():
    """Server-signed session cookies use HMAC — tampered tokens are detected."""
    _setup_path()
    from routers.chat import _sign_session_id, _verify_and_extract_session_id

    sid = str(uuid.uuid4())
    token = _sign_session_id(sid)

    # Valid round-trip
    assert _verify_and_extract_session_id(token) == sid

    # Tampered HMAC
    tampered = token[:-1] + ("x" if token[-1] != "x" else "y")
    assert _verify_and_extract_session_id(tampered) is None

    # Completely forged
    forged = f"{uuid.uuid4()}.deadbeef12345678"
    assert _verify_and_extract_session_id(forged) is None

    print("\n✅ HMAC session: tampered and forged cookies correctly rejected")
