"""
Week 4 Verification Script
Tests: context tagger, embedder, full pipeline, and vector similarity search.

Usage (from project root, server must be running):
  cd services/api && source .venv/bin/activate
  python ../../scratch/week4_verify.py

Or with a specific file:
  python ../../scratch/week4_verify.py --file=../../storage/documents/sample.pdf

Expected output:
  ✅ Embedder: 768-dim vector from nomic-embed-text
  ✅ ContextTagger: generated context for sample chunk
  ✅ Pipeline (dry run): 41 chunks, N tokens, M seconds
  ✅ Pipeline (with DB): chunks stored in PostgreSQL
  ✅ Similarity search: top result is relevant to query
"""
import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

# ── Path setup ─────────────────────────────────────────────────────────────────
root = Path(__file__).parent.parent
services_api = root / "services" / "api"
services = root / "services"

for p in [str(services_api), str(services)]:
    if p not in sys.path:
        sys.path.insert(0, p)

SAMPLE_PDF = root / "storage" / "documents" / "sample.pdf"
SAMPLE_TXT = root / "scratch" / "sample_medical.txt"
DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"


def check(label: str, ok: bool, detail: str = "") -> bool:
    icon = "✅" if ok else "❌"
    msg = f"{icon} {label}"
    if detail:
        msg += f" — {detail}"
    print(msg)
    return ok


def info(msg: str):
    print(f"ℹ️  {msg}")


async def main():
    parser = argparse.ArgumentParser(description="Week 4 verification")
    parser.add_argument(
        "--file",
        default=str(SAMPLE_PDF if SAMPLE_PDF.exists() else SAMPLE_TXT),
        help="Path to document to ingest",
    )
    parser.add_argument(
        "--no-context", action="store_true",
        help="Skip context tagging (faster, ~5 chunks test)"
    )
    parser.add_argument(
        "--no-db", action="store_true",
        help="Dry-run: skip DB insert (test embedding only)"
    )
    args = parser.parse_args()

    all_ok = True
    print(f"\n📄 Testing with: {args.file}\n")

    # ── 1. Embedder: single embed ──────────────────────────────────────────────
    try:
        from ingestion.embedder import Embedder
        from config import get_settings
        settings = get_settings()

        embedder = Embedder.from_settings(settings)
        test_vec = embedder.embed_query("What is hypertension?")
        ok = len(test_vec) == 768
        all_ok &= check(
            "Embedder: embed_query → 768-dim vector",
            ok,
            f"dim={len(test_vec)}, first_3={[round(v, 4) for v in test_vec[:3]]}"
        )
    except Exception as e:
        all_ok &= check("Embedder", False, str(e))

    # ── 2. ContextTagger: single chunk ────────────────────────────────────────
    try:
        from ingestion.context_tagger import ContextTagger

        tagger = ContextTagger(
            model=settings.ollama_chat_model,
            base_url=settings.ollama_base_url,
        )
        doc_preview = (
            "Clinical Guidelines for the Management of Hypertension. "
            "This document covers diagnosis, classification, "
            "pharmacological and non-pharmacological management."
        )
        sample_chunk = (
            "The recommended starting dose for lisinopril is 5mg once daily, "
            "with titration up to 40mg/day based on blood pressure response."
        )
        t0 = time.monotonic()
        tag_result = await tagger.tag_chunk(sample_chunk, chunk_index=0, doc_preview=doc_preview)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        ok = not tag_result.skipped and len(tag_result.context) > 20
        all_ok &= check(
            "ContextTagger: generated context for sample chunk",
            ok,
            f"{elapsed_ms}ms | context: \"{tag_result.context[:100]}...\""
        )
    except Exception as e:
        all_ok &= check("ContextTagger", False, str(e))

    # ── 3. Full Pipeline (dry run or with DB) ─────────────────────────────────
    try:
        from ingestion.pipeline import IngestionPipeline, PipelineConfig

        if args.no_db:
            pipeline = IngestionPipeline.from_settings(settings, db_session_factory=None)
            info("Dry run mode: DB insert skipped")
        else:
            from database import AsyncSessionLocal
            pipeline = IngestionPipeline.from_settings(settings, db_session_factory=AsyncSessionLocal)

        config = PipelineConfig(
            doctor_id=DEV_DOCTOR_ID,
            file_path=args.file,
            doc_type="guideline",
            specialty="cardiology",
            enable_context_tagging=not args.no_context,
        )

        info(f"Running pipeline (context_tagging={'ON' if not args.no_context else 'OFF'})...")
        info("⏳ This may take 1–3 minutes with context tagging enabled...")

        result = await pipeline.run(config)

        ok = result.success and result.chunk_count > 0
        all_ok &= check(
            f"Pipeline ({'with DB' if not args.no_db else 'dry run'}): completed",
            ok,
            (
                f"{result.chunk_count} chunks, "
                f"{result.total_tokens} tokens, "
                f"{result.pages_loaded} pages, "
                f"{result.elapsed_seconds:.1f}s"
            )
        )

        # Verify DB if not dry-run
        if not args.no_db and result.success:
            import asyncpg
            conn = await asyncpg.connect(
                host="localhost", port=5432,
                database="medical_rag",
                user="medical_rag_user",
                password="dev_password_change_in_prod",
            )

            # Check Document record
            doc = await conn.fetchrow(
                "SELECT status, chunk_count FROM documents WHERE id = $1",
                result.document_id
            )
            ok_doc = doc and doc["status"] == "indexed"
            all_ok &= check(
                "DB: Document record → status=indexed",
                ok_doc,
                f"chunk_count={doc['chunk_count'] if doc else 'N/A'}"
            )

            # Check chunks with embeddings
            chunk_count = await conn.fetchval(
                "SELECT COUNT(*) FROM chunks WHERE document_id = $1",
                result.document_id
            )
            ok_chunks = chunk_count == result.chunk_count
            all_ok &= check(
                f"DB: {chunk_count} chunks stored in PostgreSQL",
                ok_chunks,
                f"expected={result.chunk_count}"
            )

            # Verify embedding dimension
            dim_row = await conn.fetchrow(
                "SELECT vector_dims(embedding) as dim FROM chunks "
                "WHERE document_id = $1 LIMIT 1",
                result.document_id
            )
            ok_dim = dim_row and dim_row["dim"] == 768
            all_ok &= check(
                "DB: Embedding vector dimension = 768",
                ok_dim,
                f"dim={dim_row['dim'] if dim_row else 'N/A'}"
            )

            await conn.close()

    except Exception as e:
        all_ok &= check("Pipeline", False, str(e))
        raise

    # ── 4. Similarity Search via HTTP ─────────────────────────────────────────
    if not args.no_db:
        try:
            import httpx
            query = "What medications are used to treat hypertension?"
            async with httpx.AsyncClient() as client:
                r = await client.post(
                    "http://localhost:8000/api/v1/ingest/search",
                    json={"query": query, "limit": 3},
                    timeout=15,
                )
            ok = r.status_code == 200
            data = r.json()
            ok2 = ok and data.get("total_found", 0) > 0
            all_ok &= check(
                "Similarity search: returned relevant chunks",
                ok2,
                f"total_found={data.get('total_found', 0)}"
            )
            if ok2:
                top = data["results"][0]
                info(f"Top result (similarity={top['similarity']}):")
                info(f"  Page {top['page_number']} | Section: {top.get('section_title', 'N/A')}")
                info(f"  \"{top['content'][:120]}...\"")
        except Exception as e:
            all_ok &= check("Similarity search", False, str(e))

    # ── Summary ───────────────────────────────────────────────────────────────
    print()
    if all_ok:
        print("🎉 Week 4 complete — context tagger, embedder, and vector pipeline all working!")
        print(f"\n📋 Try the search endpoint:")
        print(f'   curl -X POST http://localhost:8000/api/v1/ingest/search \\')
        print(f'        -H "Content-Type: application/json" \\')
        print(f'        -d \'{{"query": "lisinopril dosing for hypertension", "limit": 5}}\'')
        print(f"\n📋 Try the upload endpoint (with your medical PDF):")
        print(f'   curl -X POST http://localhost:8000/api/v1/ingest \\')
        print(f'        -F "file=@/path/to/your/book.pdf" \\')
        print(f'        -F "enable_context_tagging=false"')
    else:
        print("⚠️  Some checks failed. See above.")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
