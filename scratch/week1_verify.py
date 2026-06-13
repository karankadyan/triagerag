"""
Week 1 Verification Script
Run this to confirm Docker services and the FastAPI app are all healthy.

Usage (from project root):
  python scratch/week1_verify.py

Expected output:
  ✅ PostgreSQL connected
  ✅ pgvector extension loaded
  ✅ Redis connected
  ✅ FastAPI /health OK
  ✅ FastAPI /health/db OK
  ✅ Dev doctor seeded in DB
"""

import asyncio
import sys

import httpx


BASE_URL = "http://localhost:8000"
DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"


def check(label: str, ok: bool, detail: str = ""):
    icon = "✅" if ok else "❌"
    msg = f"{icon} {label}"
    if detail:
        msg += f" — {detail}"
    print(msg)
    return ok


async def main():
    all_ok = True

    # ── FastAPI health check ──────────────────────────────────────────────────
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(f"{BASE_URL}/health", timeout=5)
            data = r.json()
            ok = r.status_code == 200 and data.get("status") == "healthy"
            all_ok &= check(
                "FastAPI /health",
                ok,
                f"llm_provider={data.get('llm_provider')}, model={data.get('ollama_model')}",
            )
    except Exception as e:
        all_ok &= check("FastAPI /health", False, f"Cannot connect — is uvicorn running? ({e})")

    # ── DB health check ───────────────────────────────────────────────────────
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(f"{BASE_URL}/health/db", timeout=10)
            data = r.json()
            ok = r.status_code == 200 and data.get("status") == "healthy"
            all_ok &= check("FastAPI /health/db (PostgreSQL)", ok, f"latency={data.get('latency_ms')}ms")
    except Exception as e:
        all_ok &= check("FastAPI /health/db", False, str(e))

    # ── pgvector extension check ──────────────────────────────────────────────
    try:
        import asyncpg
        conn = await asyncpg.connect(
            host="localhost", port=5432,
            database="medical_rag", user="medical_rag_user",
            password="dev_password_change_in_prod"
        )
        result = await conn.fetchval(
            "SELECT extname FROM pg_extension WHERE extname = 'vector'"
        )
        all_ok &= check("pgvector extension", result == "vector")

        # ── Dev doctor seed check ─────────────────────────────────────────────
        doctor = await conn.fetchrow(
            "SELECT id, name, slug FROM doctors WHERE id = $1",
            DEV_DOCTOR_ID
        )
        all_ok &= check(
            "Dev doctor seeded",
            doctor is not None,
            f"name={doctor['name']}, slug={doctor['slug']}" if doctor else "NOT FOUND — check init.sql",
        )
        await conn.close()
    except Exception as e:
        all_ok &= check("PostgreSQL direct connection", False, str(e))

    # ── Redis check ───────────────────────────────────────────────────────────
    try:
        import redis
        r = redis.Redis.from_url("redis://localhost:6379/0", socket_connect_timeout=3)
        pong = r.ping()
        all_ok &= check("Redis", pong, "PONG received")
    except Exception as e:
        all_ok &= check("Redis", False, str(e))

    print()
    if all_ok:
        print("🎉 Week 1 complete — all systems healthy!")
        print(f"\n📋 Dev Doctor ID for API testing:\n   X-Doctor-ID: {DEV_DOCTOR_ID}")
    else:
        print("⚠️  Some checks failed. See above for details.")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
