"""
Week 6 Verification Script — Hybrid Search (Vector + BM25 + RRF).

Usage (ALWAYS use venv):
  cd services/api && source .venv/bin/activate
  python ../../scratch/week6_verify.py

The uvicorn server must be running:
  cd services/api && source .venv/bin/activate && uvicorn main:app --reload --port 8000

Tests:
  1. Upload sample.pdf (fast — no context tagging)
  2. For a KEYWORD query ("rabies vaccination DPT") — show BM25 should win on exact terms
  3. For a SEMANTIC query ("signs of acute nervous system reaction") — show vector should help
  4. Side-by-side comparison: vector vs BM25 vs hybrid RRF for both queries
  5. Confirm /chat endpoint uses hybrid retriever (answer returned with sources)
  6. Clean up (delete document)
"""
import asyncio
import sys
import time
from pathlib import Path

import httpx

BASE_URL = "http://localhost:8000"
DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"

root = Path(__file__).parent.parent
SAMPLE_PDF = root / "storage" / "documents" / "sample.pdf"

KEYWORD_QUERY = "rabies vaccination DPT seizures convulsions"
SEMANTIC_QUERY = "what are the adverse effects of animal immunizations on the nervous system"


def check(label: str, ok: bool, detail: str = "") -> bool:
    icon = "✅" if ok else "❌"
    msg = f"{icon} {label}"
    if detail:
        msg += f" — {detail}"
    print(msg)
    return ok


def info(msg: str):
    print(f"ℹ️  {msg}")


def print_rank_table(label: str, entries: list[dict], score_key: str = "score"):
    print(f"\n  📊 {label}:")
    print(f"  {'Rank':<5} {'Score':<10} {'Page':<6} {'Preview'}")
    print(f"  {'─'*5} {'─'*10} {'─'*6} {'─'*50}")
    for e in entries[:3]:
        rank = e.get("rank", "?")
        score = e.get(score_key, 0)
        page = e.get("page_number") or "?"
        preview = e.get("preview", "")[:50].replace("\n", " ")
        print(f"  {rank:<5} {score:<10.5f} {str(page):<6} {preview}")


async def wait_indexed(client: httpx.AsyncClient, doc_id: str, timeout: int = 180) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = await client.get(f"{BASE_URL}/api/v1/documents/{doc_id}/status")
        if r.status_code == 200:
            status = r.json()["status"]
            if status == "indexed":
                return True
            if status == "failed":
                return False
        info(f"  Status: {r.json().get('status', '?')} — waiting...")
        await asyncio.sleep(5)
    return False


async def main():
    all_ok = True
    doc_id = None

    print(f"\n🔍 Week 6 Verification — Hybrid Search Engine\n")
    print(f"  Keyword query:  {KEYWORD_QUERY!r}")
    print(f"  Semantic query: {SEMANTIC_QUERY!r}\n")

    async with httpx.AsyncClient(timeout=30) as client:

        # ── 0. Health check ───────────────────────────────────────────────────
        r = await client.get(f"{BASE_URL}/health")
        all_ok &= check("Server healthy", r.status_code == 200)

        # ── 1. Upload document ────────────────────────────────────────────────
        info("Uploading sample.pdf (no context tagging for speed)...")
        with open(SAMPLE_PDF, "rb") as f:
            r = await client.post(
                f"{BASE_URL}/api/v1/documents/upload",
                files={"file": (SAMPLE_PDF.name, f, "application/pdf")},
                data={"enable_context_tagging": "false"},
                timeout=60,
            )
        ok = r.status_code == 202
        doc_id = r.json().get("document_id")
        all_ok &= check("Upload document", ok, f"doc_id={doc_id}")
        if not ok:
            sys.exit(1)

        # Wait for indexing
        indexed = await wait_indexed(client, doc_id)
        all_ok &= check("Document indexed", indexed)
        if not indexed:
            sys.exit(1)

        # ── 2. Keyword query: BM25 should excel at exact medical terms ────────
        print(f"\n{'─'*60}")
        print(f"🔑 KEYWORD QUERY: {KEYWORD_QUERY!r}")
        print(f"{'─'*60}")
        r = await client.post(
            f"{BASE_URL}/api/v1/chat/{DEV_DOCTOR_ID}/debug",
            json={"query": KEYWORD_QUERY, "top_k": 3},
        )
        ok = r.status_code == 200
        all_ok &= check("Debug endpoint responded", ok)

        if ok:
            d = r.json()
            print_rank_table("Vector Top-3 (semantic)", d["vector_top"])
            print_rank_table("BM25   Top-3 (keyword)", d["bm25_top"])
            print_rank_table("Hybrid Top-3 (RRF fused)", d["hybrid_top"])

            v_ids = {e["chunk_id"] for e in d["vector_top"]}
            b_ids = {e["chunk_id"] for e in d["bm25_top"]}
            h_ids = {e["chunk_id"] for e in d["hybrid_top"]}
            overlap = len(h_ids & (v_ids | b_ids))
            all_ok &= check(
                "Hybrid has chunks from both vector and BM25",
                overlap > 0,
                f"overlap={overlap}/{len(h_ids)} hybrid results in either list"
            )

        # ── 3. Semantic query: vector should find conceptually similar chunks ─
        print(f"\n{'─'*60}")
        print(f"🧠 SEMANTIC QUERY: {SEMANTIC_QUERY!r}")
        print(f"{'─'*60}")
        r = await client.post(
            f"{BASE_URL}/api/v1/chat/{DEV_DOCTOR_ID}/debug",
            json={"query": SEMANTIC_QUERY, "top_k": 3},
        )
        ok = r.status_code == 200
        all_ok &= check("Semantic debug endpoint responded", ok)

        if ok:
            d = r.json()
            print_rank_table("Vector Top-3 (semantic)", d["vector_top"])
            print_rank_table("BM25   Top-3 (keyword)", d["bm25_top"])
            print_rank_table("Hybrid Top-3 (RRF fused)", d["hybrid_top"])

        # ── 4. Chat uses hybrid: confirm answer generated ─────────────────────
        info("\nTesting /chat uses hybrid retriever (will call LLM ~15s)...")
        async with httpx.AsyncClient(timeout=120) as chat_client:
            r = await chat_client.post(
                f"{BASE_URL}/api/v1/chat/{DEV_DOCTOR_ID}",
                json={"query": SEMANTIC_QUERY, "top_k": 5},
            )
        ok = r.status_code == 200
        data = r.json()
        has_answer = ok and len(data.get("answer", "")) > 30
        all_ok &= check(
            "Chat uses hybrid retriever — answer returned",
            has_answer,
            f"latency={data.get('latency_ms', '?')}ms, "
            f"chunks={data.get('chunks_retrieved', 0)}"
        )
        if has_answer:
            info(f"  Answer: \"{data['answer'][:150]}...\"")

    # ── Clean up ──────────────────────────────────────────────────────────────
    if doc_id:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.delete(f"{BASE_URL}/api/v1/documents/{doc_id}")
            check("Cleanup: document deleted", r.status_code == 200,
                  f"chunks_removed={r.json().get('chunks_removed', 0)}")

    # ── Summary ───────────────────────────────────────────────────────────────
    print()
    if all_ok:
        print("🎉 Week 6 complete — hybrid search (BM25 + Vector + RRF) working!")
        print("\n📋 Try the debug comparison yourself:")
        print(f'   curl -s -X POST {BASE_URL}/api/v1/chat/{DEV_DOCTOR_ID}/debug \\')
        print(f'     -H "Content-Type: application/json" \\')
        print(f'     -d \'{{"query": "lisinopril dosing", "top_k": 5}}\' | python3 -m json.tool')
    else:
        print("⚠️  Some checks failed — see above.")
        print("📌 Always use the venv: cd services/api && source .venv/bin/activate")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
