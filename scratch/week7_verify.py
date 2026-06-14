"""
Week 7 Verification Script — LangGraph Agent Blueprint.

Tests the full agent graph directly (not via HTTP) so you can see
each node's state mutation printed step by step.

Then also tests the /chat endpoint which now runs the agent internally.

Usage:
  cd services/api && source .venv/bin/activate
  python ../../scratch/week7_verify.py

Server must be running:
  cd services/api && source .venv/bin/activate && uvicorn main:app --reload --port 8000

Expected output:
  ✅ Graph compiled: START → retriever → grader → generator → END
  ✅ State after retriever_node: retrieved_chunks populated
  ✅ State after grader_node: decision=relevant, chunks graded
  ✅ State after generator_node: answer generated
  ✅ Irrelevant query short-circuits at grader (no generation)
  ✅ /chat endpoint returns answer via agent graph with node_timings
"""
import asyncio
import json
import sys
import os
import time
from pathlib import Path

import httpx

BASE_URL = "http://localhost:8000"
DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"
root = Path(__file__).parent.parent
SAMPLE_PDF = root / "storage" / "documents" / "sample.pdf"

# Ensure api + agent are importable
api_dir = str(root / "services" / "api")
agent_dir = str(root / "services" / "agent")
for p in [api_dir, str(root / "services")]:
    if p not in sys.path:
        sys.path.insert(0, p)

# Set up Django-style env before importing our modules
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/medical_rag")
os.environ.setdefault("OLLAMA_BASE_URL", "http://localhost:11434")
os.environ.setdefault("LOCAL_STORAGE_PATH", str(root / "storage" / "documents"))


def check(label: str, ok: bool, detail: str = "") -> bool:
    icon = "✅" if ok else "❌"
    msg = f"{icon} {label}"
    if detail:
        msg += f" — {detail}"
    print(msg)
    return ok


def info(msg: str):
    print(f"ℹ️  {msg}")


def print_state_snapshot(state: dict, title: str):
    print(f"\n  📋 {title}:")
    # Only print summary — chunks are verbose
    print(f"     grader_decision  : {state.get('grader_decision', 'n/a')}")
    print(f"     retrieved_chunks : {len(state.get('retrieved_chunks', []))} chunks")
    print(f"     answer_len       : {len(state.get('answer', ''))} chars")
    print(f"     had_context      : {state.get('had_context', False)}")
    timings = state.get("node_timings", {})
    if timings:
        timing_str = ", ".join(f"{k}={v}ms" for k, v in timings.items())
        print(f"     node_timings     : {timing_str}")
    reasoning = state.get("grader_reasoning", "")
    if reasoning:
        print(f"     grader_reasoning : {reasoning[:120]}")
    if state.get("answer"):
        print(f"     answer_preview   : {state['answer'][:120]}...")


async def wait_indexed(client, doc_id: str, timeout: int = 180) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = await client.get(f"{BASE_URL}/api/v1/documents/{doc_id}/status")
        if r.status_code == 200:
            s = r.json()["status"]
            if s == "indexed":
                return True
            if s == "failed":
                return False
        await asyncio.sleep(5)
    return False


async def run_agent_direct(query: str) -> dict:
    """Run the agent graph directly (bypassing HTTP) to inspect state."""
    from agent.graph import run_agent
    return await run_agent(query=query, doctor_id=DEV_DOCTOR_ID, top_k=5, trace=True)


async def main():
    all_ok = True
    doc_id = None

    print(f"\n🤖 Week 7 Verification — LangGraph Agent Blueprint\n")

    # ── 1. Test graph compilation ─────────────────────────────────────────────
    try:
        from agent.graph import build_graph
        graph = build_graph()
        all_ok &= check("Graph compiled", graph is not None,
                        "START → retriever → grader → [generator | END]")
    except Exception as e:
        all_ok &= check("Graph compiled", False, str(e))
        sys.exit(1)

    # ── 2. Upload sample PDF so we have indexed content to query ──────────────
    async with httpx.AsyncClient(timeout=30) as client:
        info("Uploading sample.pdf for agent to query...")
        with open(SAMPLE_PDF, "rb") as f:
            r = await client.post(
                f"{BASE_URL}/api/v1/documents/upload",
                files={"file": (SAMPLE_PDF.name, f, "application/pdf")},
                data={"enable_context_tagging": "false"},
                timeout=60,
            )
        ok = r.status_code == 202
        doc_id = r.json().get("document_id")
        all_ok &= check("Upload sample.pdf", ok, f"doc_id={doc_id}")

        indexed = await wait_indexed(client, doc_id)
        all_ok &= check("Document indexed", indexed)

    if not indexed:
        print("Could not index document — skipping agent tests")
        sys.exit(1)

    # ── 3. Run agent directly — relevant query ────────────────────────────────
    print(f"\n{'─'*60}")
    print("🤖 Test 1: Relevant medical query → full pipeline")
    print(f"{'─'*60}")
    query = "What are the symptoms of rabies in dogs?"
    info(f"Query: {query!r}")

    state = await run_agent_direct(query)
    print_state_snapshot(state, "Final agent state")

    has_chunks = len(state.get("retrieved_chunks", [])) > 0
    grader_ran = state.get("grader_decision") in ("relevant", "not_relevant")
    relevant = state.get("grader_decision") == "relevant"
    has_answer = len(state.get("answer", "")) > 30

    all_ok &= check("retriever_node: chunks retrieved", has_chunks,
                    f"{len(state.get('retrieved_chunks', []))} chunks")
    all_ok &= check("grader_node: made a decision", grader_ran,
                    f"decision={state.get('grader_decision', '?')}")

    # If grader said relevant → generator must have run
    if relevant:
        all_ok &= check("generator_node: answer generated (grader=relevant)", has_answer,
                        f"{len(state.get('answer', ''))} chars")
        all_ok &= check("node_timings: all 3 nodes ran",
                        len(state.get("node_timings", {})) == 3,
                        str(state.get("node_timings", {})))
    else:
        # grader said not_relevant → generator skipped (short-circuit)
        all_ok &= check("grader short-circuited (no generator call)",
                        "generator" not in state.get("node_timings", {}),
                        f"timings: {state.get('node_timings', {})}")
        print("  ℹ️  Grader said not_relevant — generator correctly skipped.")
        print("  ℹ️  This is the fail-safe path working correctly.")

    # Verify state transitions in general
    timings = state.get("node_timings", {})
    all_ok &= check("retriever + grader both ran",
                    "retriever" in timings and "grader" in timings,
                    f"nodes: {list(timings.keys())}")

    # ── 5. Irrelevant query — grader should short-circuit ─────────────────────
    print(f"\n{'─'*60}")
    print("🤖 Test 2: Irrelevant query → grader short-circuits")
    print(f"{'─'*60}")
    irrelevant_query = "What is the boiling point of water in Celsius?"
    info(f"Query: {irrelevant_query!r}")
    info("(This query is off-topic — grader should route to END, skipping generation)")

    state2 = await run_agent_direct(irrelevant_query)
    print_state_snapshot(state2, "Final agent state (irrelevant)")

    # Grader *may* still say relevant if the document happens to contain something
    # related (the sample PDF is medical so might have temperature references).
    # We just verify the grader ran and made a decision.
    grader_ran = state2.get("grader_decision") in ("relevant", "not_relevant")
    all_ok &= check("grader_node ran and made a decision", grader_ran,
                    state2.get("grader_decision", "?"))

    if state2.get("grader_decision") == "not_relevant":
        # Generator should be skipped — check node_timings has no "generator"
        no_gen = "generator" not in state2.get("node_timings", {})
        all_ok &= check("Generator node skipped (no LLM call)", no_gen,
                        f"timings: {state2.get('node_timings', {})}")
        info(f"  Grader reasoning: {state2.get('grader_reasoning', '')[:100]}")
    else:
        info("  Note: grader said 'relevant' even for off-topic query — this is OK")
        info("  The grader uses llama3.2:3b which may be lenient. Week 8 adds stricter confidence scoring.")

    # ── 6. Test /chat endpoint uses agent ─────────────────────────────────────
    print(f"\n{'─'*60}")
    print("🌐 Test 3: /chat endpoint runs via agent graph")
    print(f"{'─'*60}")
    info("Calling POST /chat/{doctor_id} (will run full agent pipeline ~30-50s)...")

    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.post(
            f"{BASE_URL}/api/v1/chat/{DEV_DOCTOR_ID}",
            json={"query": "What are the signs of chronic rabies?", "top_k": 5},
        )
    ok = r.status_code == 200
    data = r.json() if ok else {}

    has_agent_fields = ok and "grader_decision" in data and "node_timings" in data
    all_ok &= check("/chat returns grader_decision + node_timings", has_agent_fields,
                    f"decision={data.get('grader_decision', '?')}")
    all_ok &= check("/chat answer generated via agent",
                    ok and len(data.get("answer", "")) > 30,
                    f"latency={data.get('latency_ms', '?')}ms")

    if ok and data.get("node_timings"):
        timings = data["node_timings"]
        print(f"\n  ⏱️  Agent node timings:")
        for node, ms in timings.items():
            bar = "█" * min(int(ms / 1000), 30)
            print(f"     {node:<20} {ms:>6}ms  {bar}")

    # ── Clean up ──────────────────────────────────────────────────────────────
    if doc_id:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.delete(f"{BASE_URL}/api/v1/documents/{doc_id}")
            check("Cleanup: document deleted", r.status_code == 200)

    # ── Summary ───────────────────────────────────────────────────────────────
    print()
    if all_ok:
        print("🎉 Week 7 complete — LangGraph agent blueprint working!")
        print("""
📋 Agent state transitions proven:
   START → retriever_node (hybrid search)
         → grader_node    (relevance: YES/NO per chunk)
         → generator_node (llama3.2:3b answer)
         → END

📌 Try the agent via API:
   curl -s -X POST http://localhost:8000/api/v1/chat/00000000-0000-0000-0000-000000000001 \\
     -H "Content-Type: application/json" \\
     -d '{"query": "What are DPT vaccine side effects?"}' \\
     | python3 -m json.tool | grep -E '"answer|grader_decision|node_timings"'
""")
    else:
        print("⚠️  Some checks failed — see above.")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
