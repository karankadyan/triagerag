"""
Week 2 Verification Script
Tests: ORM models, Alembic state, and tenant middleware.

Usage (from project root):
  cd services/api && source .venv/bin/activate
  python ../../scratch/week2_verify.py

Expected output:
  ✅ Alembic: at head revision
  ✅ ORM: Doctor model queries DB correctly
  ✅ ORM: Chunk model has Vector embedding column
  ✅ Tenant route: X-Doctor-ID header resolves to dev doctor
  ✅ Tenant route: missing header returns 400
  ✅ No-tenant route: works without header
"""

import asyncio
import sys
import httpx

BASE_URL = "http://localhost:8000"
DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"
DB_CONFIG = dict(
    host="localhost", port=5432,
    database="medical_rag", user="medical_rag_user",
    password="dev_password_change_in_prod"
)


def check(label: str, ok: bool, detail: str = "") -> bool:
    icon = "✅" if ok else "❌"
    msg = f"{icon} {label}"
    if detail:
        msg += f" — {detail}"
    print(msg)
    return ok


async def main():
    all_ok = True

    # ── 1. Alembic state ──────────────────────────────────────────────────────
    import subprocess, os
    result = subprocess.run(
        ["bash", "-c", "source .venv/bin/activate && alembic current 2>&1"],
        capture_output=True, text=True, cwd=os.path.join(os.getcwd(), "services/api")
    )
    at_head = "head" in result.stdout
    all_ok &= check("Alembic: at head revision", at_head, result.stdout.strip().splitlines()[-1] if result.stdout else "no output")

    # ── 2. ORM model — Doctor ─────────────────────────────────────────────────
    try:
        import asyncpg
        conn = await asyncpg.connect(**DB_CONFIG)

        # Check doctors table exists with expected columns
        cols = await conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name='doctors' ORDER BY column_name"
        )
        col_names = {r["column_name"] for r in cols}
        expected = {"id", "email", "name", "slug", "llm_model", "embedding_model", "confidence_threshold"}
        missing = expected - col_names
        all_ok &= check("ORM: doctors table has all expected columns", not missing,
                         f"missing={missing}" if missing else f"{len(col_names)} columns ✓")

        # ── 3. ORM — Chunk vector column ──────────────────────────────────────
        chunk_cols = await conn.fetch(
            "SELECT column_name, udt_name FROM information_schema.columns "
            "WHERE table_name='chunks'"
        )
        chunk_col_map = {r["column_name"]: r["udt_name"] for r in chunk_cols}
        has_vector = "embedding" in chunk_col_map and chunk_col_map["embedding"] == "vector"
        all_ok &= check("ORM: Chunk.embedding is pgvector type", has_vector,
                         f"udt={chunk_col_map.get('embedding','NOT FOUND')}")

        # ── 4. Alembic version tracking table ────────────────────────────────
        version = await conn.fetchval("SELECT version_num FROM alembic_version")
        all_ok &= check("Alembic: version table exists", version is not None, f"rev={version}")

        await conn.close()
    except Exception as e:
        all_ok &= check("DB connection for ORM checks", False, str(e))

    # ── 5. Tenant middleware — header present ─────────────────────────────────
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(
                f"{BASE_URL}/api/v1/debug/tenant",
                headers={"X-Doctor-ID": DEV_DOCTOR_ID},
                timeout=5,
            )
            data = r.json()
            ok = r.status_code == 200 and data.get("tenant_resolved") is True
            all_ok &= check(
                "Tenant middleware: X-Doctor-ID header resolves",
                ok,
                f"name={data.get('doctor_name')}, model={data.get('llm_model')}"
            )
    except Exception as e:
        all_ok &= check("Tenant middleware: header test", False, str(e))

    # ── 6. Tenant middleware — missing header returns 400 ─────────────────────
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(f"{BASE_URL}/api/v1/debug/tenant", timeout=5)
            ok = r.status_code == 400
            err = r.json().get("detail", {}).get("error", "")
            all_ok &= check(
                "Tenant middleware: missing header → 400",
                ok,
                f"error={err}"
            )
    except Exception as e:
        all_ok &= check("Tenant middleware: missing header test", False, str(e))

    # ── 7. Optional tenant route — works without header ───────────────────────
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(f"{BASE_URL}/api/v1/debug/no-tenant", timeout=5)
            data = r.json()
            ok = r.status_code == 200 and data.get("has_tenant") is False
            all_ok &= check("No-tenant route: works without X-Doctor-ID", ok, f"has_tenant={data.get('has_tenant')}")
    except Exception as e:
        all_ok &= check("No-tenant route", False, str(e))

    # ── Summary ───────────────────────────────────────────────────────────────
    print()
    if all_ok:
        print("🎉 Week 2 complete — ORM models, migrations, and tenant middleware all healthy!")
        print(f"\n📋 Use this header in all API calls for testing:")
        print(f"   X-Doctor-ID: {DEV_DOCTOR_ID}")
        print(f"\n📦 Model files created:")
        print("   services/api/models/doctor.py")
        print("   services/api/models/patient.py")
        print("   services/api/models/document.py")
        print("   services/api/models/chunk.py          ← has Vector(768) embedding")
        print("   services/api/models/audit_log.py")
        print("   services/api/models/review_queue.py")
        print("   services/api/models/super_admin.py")
    else:
        print("⚠️  Some checks failed. See above.")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
