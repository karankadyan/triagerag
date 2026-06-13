"""
Week 5 Verification Script
Tests: document upload via API, status polling, and chat RAG endpoint.

IMPORTANT: Run using the venv Python — never system python3:
  cd services/api && source .venv/bin/activate
  python ../../scratch/week5_verify.py

The uvicorn server must be running:
  cd services/api && source .venv/bin/activate
  uvicorn main:app --reload --host 0.0.0.0 --port 8000

Expected output:
  ✅ Upload endpoint: 202 Accepted, document_id returned
  ✅ Status endpoint: document status tracked
  ✅ List documents: returns document list
  ✅ Chat endpoint: answer with citations for medical query
  ✅ Delete endpoint: document + chunks removed
"""
import asyncio
import json
import sys
import time
from pathlib import Path

import httpx

BASE_URL = "http://localhost:8000"
DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"

root = Path(__file__).parent.parent
SAMPLE_PDF = root / "storage" / "documents" / "sample.pdf"


def check(label: str, ok: bool, detail: str = "") -> bool:
    icon = "✅" if ok else "❌"
    msg = f"{icon} {label}"
    if detail:
        msg += f" — {detail}"
    print(msg)
    return ok


def info(msg: str):
    print(f"ℹ️  {msg}")


async def wait_for_indexed(client: httpx.AsyncClient, doc_id: str, timeout: int = 300) -> str:
    """Poll the status endpoint until the document is indexed or failed."""
    deadline = time.time() + timeout
    last_status = "pending"
    while time.time() < deadline:
        r = await client.get(f"{BASE_URL}/api/v1/documents/{doc_id}/status")
        if r.status_code == 200:
            last_status = r.json()["status"]
            if last_status in ("indexed", "failed"):
                return last_status
        info(f"  Status: {last_status} — waiting...")
        await asyncio.sleep(5)
    return last_status


async def main():
    all_ok = True
    doc_id = None

    print(f"\n🏥 Week 5 Verification — Chat & Documents API\n")

    async with httpx.AsyncClient(timeout=30) as client:

        # ── 0. Health check ───────────────────────────────────────────────────
        r = await client.get(f"{BASE_URL}/health")
        all_ok &= check("Server healthy", r.status_code == 200, r.json().get("status", ""))

        # ── 1. Upload document ────────────────────────────────────────────────
        info(f"Uploading {SAMPLE_PDF.name}...")
        with open(SAMPLE_PDF, "rb") as f:
            r = await client.post(
                f"{BASE_URL}/api/v1/documents/upload",
                files={"file": (SAMPLE_PDF.name, f, "application/pdf")},
                data={
                    "doc_type": "guideline",
                    "specialty": "general",
                    "enable_context_tagging": "false",  # Fast for verification
                },
            )

        ok = r.status_code == 202
        data = r.json()
        doc_id = data.get("document_id")
        all_ok &= check(
            "POST /documents/upload → 202 Accepted",
            ok,
            f"doc_id={doc_id}"
        )
        if not ok or not doc_id:
            print("Upload failed — cannot continue. Check server logs.")
            sys.exit(1)

        # ── 2. Poll status until indexed ──────────────────────────────────────
        info("Polling status until indexed (this may take 30-120 seconds)...")
        info("⏳ Embedding 41 chunks without context tagging...")

        final_status = await wait_for_indexed(client, doc_id, timeout=300)

        ok = final_status == "indexed"
        all_ok &= check(
            "GET /documents/{id}/status → indexed",
            ok,
            f"final_status={final_status}"
        )

        if final_status != "indexed":
            info("Document did not index — check server logs for errors.")

        # ── 3. List documents ─────────────────────────────────────────────────
        r = await client.get(f"{BASE_URL}/api/v1/documents")
        ok = r.status_code == 200
        docs_data = r.json()
        all_ok &= check(
            "GET /documents → list returned",
            ok,
            f"total={docs_data.get('total', 0)} documents"
        )

        # ── 4. Chat: ask a medical question ───────────────────────────────────
        if final_status == "indexed":
            info("Testing chat endpoint (will call LLM — may take 15-30s)...")
            query = "What are the signs and symptoms described in the document?"

            async with httpx.AsyncClient(timeout=120) as chat_client:
                r = await chat_client.post(
                    f"{BASE_URL}/api/v1/chat/{DEV_DOCTOR_ID}",
                    json={
                        "query": query,
                        "top_k": 3,
                        "min_similarity": 0.2,
                    },
                )

            ok = r.status_code == 200
            chat_data = r.json()
            has_answer = ok and len(chat_data.get("answer", "")) > 50
            has_sources = ok and len(chat_data.get("sources", [])) > 0

            all_ok &= check(
                "POST /chat/{doctor_id} → answer generated",
                has_answer,
                f"latency={chat_data.get('latency_ms', '?')}ms, "
                f"chunks={chat_data.get('chunks_retrieved', 0)}"
            )
            all_ok &= check(
                "Chat response has source citations",
                has_sources,
                f"{len(chat_data.get('sources', []))} sources"
            )

            if has_answer:
                print("\n" + "─" * 60)
                print("💬 Chat Q&A Preview:")
                print(f"  Q: {query}")
                print(f"  A: {chat_data['answer'][:300]}...")
                if has_sources:
                    src = chat_data["sources"][0]
                    print(f"\n  Top source: {src['filename']} p.{src.get('page_number','?')}"
                          f" (sim={src['similarity']})")
                print("─" * 60 + "\n")
        else:
            info("Skipping chat test (document not indexed)")

        # ── 5. Delete document ────────────────────────────────────────────────
        if doc_id:
            r = await client.delete(f"{BASE_URL}/api/v1/documents/{doc_id}")
            ok = r.status_code == 200
            del_data = r.json()
            all_ok &= check(
                "DELETE /documents/{id} → removed",
                ok,
                f"chunks_removed={del_data.get('chunks_removed', 0)}"
            )

    # ── Summary ───────────────────────────────────────────────────────────────
    print()
    if all_ok:
        print("🎉 Week 5 complete — documents API and chat endpoint all working!")
        print("\n📋 Try chat yourself:")
        print(f'   curl -s -X POST {BASE_URL}/api/v1/chat/{DEV_DOCTOR_ID} \\')
        print(f'     -H "Content-Type: application/json" \\')
        print(f'     -d \'{{"query": "What is the recommended treatment?", "top_k": 5}}\' | python3 -m json.tool')
        print("\n📋 Upload your own medical PDF:")
        print(f'   curl -s -X POST {BASE_URL}/api/v1/documents/upload \\')
        print(f'     -F "file=@/path/to/book.pdf" \\')
        print(f'     -F "enable_context_tagging=false" | python3 -m json.tool')
        print("\n📌 Remember: always use the venv!")
        print("   cd services/api && source .venv/bin/activate")
    else:
        print("⚠️  Some checks failed. See above.")
        print("📌 Common issue: running with system python3 instead of venv python.")
        print("   Use: cd services/api && source .venv/bin/activate && python ../../scratch/week5_verify.py")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
