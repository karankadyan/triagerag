"""
Week 3 Verification Script
Tests: document loaders, recursive chunker, and SemanticChunker availability.

Usage (from project root):
  cd services/api && source .venv/bin/activate
  python ../../scratch/week3_verify.py

Or with a real PDF:
  python ../../scratch/week3_verify.py --file=/path/to/medical_book.pdf

Expected output:
  ✅ TextLoader: extracted N pages
  ✅ RecursiveChunker: N chunks, avg M tokens/chunk
  ✅ Sample chunks printed as JSON
  ℹ️  SemanticChunker: Ollama status check (ready or instructions to pull)
"""
import argparse
import json
import os
import sys
from pathlib import Path

# ── Path setup: allow running from either root or services/api ─────────────────
root = Path(__file__).parent.parent
services_api = root / "services" / "api"
services_ingestion = root / "services"
sys.path.insert(0, str(services_api))
sys.path.insert(0, str(services_ingestion))
sys.path.insert(0, str(root))

SAMPLE_TXT = root / "scratch" / "sample_medical.txt"


def check(label: str, ok: bool, detail: str = "") -> bool:
    icon = "✅" if ok else "❌"
    msg = f"{icon} {label}"
    if detail:
        msg += f" — {detail}"
    print(msg)
    return ok


def info(msg: str):
    print(f"ℹ️  {msg}")


def main():
    parser = argparse.ArgumentParser(description="Week 3 verification")
    parser.add_argument(
        "--file",
        default=str(SAMPLE_TXT),
        help="Path to document to test (PDF, DOCX, or TXT)",
    )
    args = parser.parse_args()

    all_ok = True
    file_path = args.file
    print(f"\n📄 Testing with: {file_path}\n")

    # ── 1. Test LoaderFactory ─────────────────────────────────────────────────
    try:
        from ingestion.loaders.loader_factory import LoaderFactory
        from ingestion.loaders.base import LoadedPage

        pages = LoaderFactory.load(file_path)
        ok = len(pages) > 0
        all_ok &= check(
            f"Loader ({Path(file_path).suffix}): extracted pages",
            ok,
            f"{len(pages)} pages, first page {pages[0].estimated_tokens} tokens"
        )

        # Show first page preview
        if pages:
            preview = pages[0].text[:200].replace("\n", " ")
            info(f"First page preview: \"{preview}...\"")
            if pages[0].section_title:
                info(f"Detected section title: \"{pages[0].section_title}\"")

    except Exception as e:
        all_ok &= check("LoaderFactory", False, str(e))
        print("Cannot continue — loader failed.")
        sys.exit(1)

    # ── 2. Test RecursiveChunker ──────────────────────────────────────────────
    try:
        from ingestion.chunkers.recursive_chunker import RecursiveChunker

        chunker = RecursiveChunker(chunk_size=1200, chunk_overlap=200)
        chunks = chunker.chunk(pages)

        ok = len(chunks) > 0
        all_ok &= check(
            "RecursiveChunker: produced chunks",
            ok,
            f"{len(chunks)} chunks from {len(pages)} pages"
        )

        stats = chunker.stats(chunks)
        ok2 = stats.get("avg_token_length", 0) > 0
        all_ok &= check(
            "RecursiveChunker: token stats valid",
            ok2,
            f"avg={stats['avg_token_length']} tokens, "
            f"min={stats['min_token_length']}, max={stats['max_token_length']}"
        )

    except Exception as e:
        all_ok &= check("RecursiveChunker", False, str(e))
        chunks = []
        stats = {}

    # ── 3. Verify chunk data quality ──────────────────────────────────────────
    if chunks:
        # Check that page numbers are preserved
        has_page_nums = any(c.page_number is not None for c in chunks)
        all_ok &= check(
            "Chunks have page_number metadata",
            has_page_nums,
            f"page_numbers={sorted(set(c.page_number for c in chunks if c.page_number))[:5]}..."
        )

        # Check that section titles are detected
        has_sections = any(c.section_title is not None for c in chunks)
        info(
            f"Sections detected: {'yes' if has_sections else 'no (single-section document)'}"
        )

        # Check no chunk is too short
        too_short = [c for c in chunks if c.word_count < 10]
        all_ok &= check(
            "No chunks are too short (< 10 words)",
            len(too_short) == 0,
            f"{len(too_short)} chunks below minimum" if too_short else "all chunks valid"
        )

        # Check embedding_text() works
        sample = chunks[0].embedding_text()
        all_ok &= check(
            "ChunkResult.embedding_text() returns content",
            len(sample) > 0,
            f"{len(sample)} chars"
        )

    # ── 4. SemanticChunker availability ───────────────────────────────────────
    try:
        from ingestion.chunkers.semantic_chunker import SemanticChunker
        available, msg = SemanticChunker.check_ollama_available()
        if available:
            info("SemanticChunker: Ollama + nomic-embed-text ready ✅ (will be used in Week 4)")
        else:
            info(f"SemanticChunker: not yet ready — {msg}")
            info("To prepare for Week 4: ollama pull nomic-embed-text")
    except Exception as e:
        info(f"SemanticChunker check skipped: {e}")

    # ── 5. Print JSON output ──────────────────────────────────────────────────
    print("\n" + "─" * 60)
    print("📊 Chunk Analysis (JSON):")
    print(json.dumps(stats, indent=2, default=str))
    print("─" * 60)

    print()
    if all_ok:
        print("🎉 Week 3 complete — document parsers and chunkers all working!")
        print(f"\n📦 Ingestion modules ready:")
        print("   services/ingestion/loaders/pdf_loader.py")
        print("   services/ingestion/loaders/docx_loader.py")
        print("   services/ingestion/loaders/text_loader.py")
        print("   services/ingestion/loaders/loader_factory.py")
        print("   services/ingestion/chunkers/recursive_chunker.py")
        print("   services/ingestion/chunkers/semantic_chunker.py")
        print("\n💡 Next (Week 4): Context tagger + Ollama embeddings + vector store insert")
    else:
        print("⚠️  Some checks failed. See above.")
        sys.exit(1)


if __name__ == "__main__":
    main()
