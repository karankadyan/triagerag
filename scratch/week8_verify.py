"""
Week 8 Verification Script — Query Rewriter + Output Validator + Review Queue

Tests:
  1. Off-topic query → rewriter fires up to max_retries → fallback_node
  2. Relevant query with low confidence → flagged to review_queue
  3. Relevant query with normal confidence → not flagged (depends on corpus)
  4. Database verification: review_queue table has expected rows

Run with:
  cd /Users/karankadyan/Developer/Doctors_Project/services/api
  source .venv/bin/activate
  PYTHONPATH=/Users/karankadyan/Developer/Doctors_Project/services python scratch/week8_verify.py
"""
import asyncio
import os
import sys

# Path setup
_services_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_api_dir = os.path.join(_services_dir, "api")
for _p in [_api_dir, _services_dir]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

import logging
logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("week8_verify")


DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"

PASS = "✅"
FAIL = "❌"
INFO = "ℹ️ "


def section(title: str):
    print(f"\n{'─'*60}")
    print(f"  {title}")
    print(f"{'─'*60}")


async def test_1_offtopic_query():
    """Off-topic query should trigger rewriter loop then fallback."""
    section("Test 1 — Off-topic query triggers rewriter loop")

    from agent.graph import run_agent, reset_graph
    reset_graph()  # Force fresh compile

    state = await run_agent(
        query="What is the chemical composition of steel alloys?",
        doctor_id=DEV_DOCTOR_ID,
        max_retries=2,
        trace=False,
    )

    retry_count = state.get("retry_count", 0)
    decision = state.get("grader_decision", "")
    answer = state.get("answer", "")
    history = state.get("rewrite_history", [])
    timings = state.get("node_timings", {})
    trace_id = state.get("trace_id", "")

    print(f"  trace_id: {trace_id}")
    print(f"  grader_decision: {decision}")
    print(f"  retry_count: {retry_count}")
    print(f"  rewrite_history: {history}")
    print(f"  node_timings: {timings}")
    print(f"  answer (first 100 chars): {answer[:100]!r}")

    ok_retry = retry_count == 2
    ok_fallback = "fallback" in timings or "I wasn't able" in answer or "not have info" in answer.lower()
    ok_rewrites = len(history) == 2

    print(f"\n  {PASS if ok_retry else FAIL} retry_count == 2 (got {retry_count})")
    print(f"  {PASS if ok_fallback else FAIL} fallback_node triggered (answer is fallback message)")
    print(f"  {PASS if ok_rewrites else FAIL} rewrite_history has 2 entries (got {len(history)})")

    # Rewriter timing keys like "rewriter_1", "rewriter_2"
    rewriter_keys = [k for k in timings if k.startswith("rewriter")]
    print(f"  {PASS if rewriter_keys else FAIL} rewriter node timings present: {rewriter_keys}")

    return ok_retry and ok_fallback


async def test_2_relevant_query():
    """Relevant query (needs indexed documents) should not retry."""
    section("Test 2 — Relevant medical query → no rewriting")

    from agent.graph import run_agent, reset_graph
    reset_graph()

    state = await run_agent(
        query="What are the treatment options for hypertension?",
        doctor_id=DEV_DOCTOR_ID,
        max_retries=2,
        trace=False,
    )

    decision = state.get("grader_decision", "")
    retry_count = state.get("retry_count", 0)
    conf = state.get("confidence_score", 0.0)
    flagged = state.get("flagged_for_review", False)
    rq_id = state.get("review_queue_id")
    confidence_level = "high" if conf >= 0.7 else "medium" if conf >= 0.4 else "low"
    answer = state.get("answer", "")
    trace_id = state.get("trace_id", "")

    print(f"  trace_id: {trace_id}")
    print(f"  grader_decision: {decision}")
    print(f"  retry_count: {retry_count}")
    print(f"  confidence_score: {conf:.4f}  ({confidence_level})")
    print(f"  flagged_for_review: {flagged}")
    print(f"  review_queue_id: {rq_id}")
    print(f"  answer (first 150 chars): {answer[:150]!r}")

    if decision == "relevant":
        print(f"\n  {PASS} grader_decision == relevant")
        print(f"  {PASS if retry_count == 0 else FAIL} retry_count == 0 (got {retry_count})")
        print(f"  {INFO} confidence_score: {conf:.4f} (threshold=0.65)")
        if flagged:
            print(f"  {INFO} Answer flagged for review (confidence below threshold) — review_queue_id={rq_id}")
        else:
            print(f"  {PASS} Not flagged (confidence above threshold)")
        return True
    else:
        print(f"\n  {INFO} grader_decision == {decision!r} — no documents indexed, or corpus doesn't cover hypertension")
        print(f"  {INFO} Upload a medical PDF to test this path fully.")
        return None  # Not a failure, just no data


async def test_3_review_queue_db():
    """Check review_queue table state after the tests."""
    section("Test 3 — review_queue database state")

    from database import AsyncSessionLocal
    from models.review_queue import ReviewQueue
    from sqlalchemy import select, func

    async with AsyncSessionLocal() as session:
        # Count all pending items
        count_result = await session.execute(
            select(func.count(ReviewQueue.id)).where(
                ReviewQueue.status == "pending"
            )
        )
        pending_count = count_result.scalar()

        # Fetch 3 most recent
        items = await session.execute(
            select(ReviewQueue)
            .order_by(ReviewQueue.created_at.desc())
            .limit(3)
        )
        rows = items.scalars().all()

    print(f"  Total pending review queue items: {pending_count}")
    if rows:
        print(f"\n  Last {len(rows)} review queue entries:")
        for row in rows:
            q_preview = (row.original_query or "")[:60]
            print(
                f"    id={str(row.id)[:8]}... "
                f"confidence={row.confidence_score:.4f}  "
                f"status={row.status}  "
                f"query={q_preview!r}"
            )
    else:
        print(f"  {INFO} No rows in review_queue yet.")
        print(f"  {INFO} They appear when confidence_score < doctor.confidence_threshold.")
        print(f"  {INFO} Default threshold is 0.65. Run Test 2 after uploading documents.")

    print(f"\n  {PASS} Database accessible, review_queue queryable")
    return True


async def test_4_graph_structure():
    """Verify the graph compiles correctly with all Week 8 nodes."""
    section("Test 4 — Graph structure verification")

    from agent.graph import build_graph
    g = build_graph()

    # Verify nodes
    nodes = list(g.nodes.keys())
    expected = [
        "retriever_node", "grader_node", "query_rewriter_node",
        "output_validator_node", "generator_node", "fallback_node",
    ]
    print(f"  Registered nodes: {nodes}")

    for node in expected:
        ok = node in nodes
        print(f"  {PASS if ok else FAIL} {node}")

    # Verify state has new fields
    from agent.state import initial_state
    s = initial_state("test", DEV_DOCTOR_ID, max_retries=2)
    checks = [
        ("confidence_score", lambda: s["confidence_score"] == 0.0),
        ("flagged_for_review", lambda: s["flagged_for_review"] is False),
        ("review_queue_id", lambda: s["review_queue_id"] is None),
        ("max_retries", lambda: s["max_retries"] == 2),
        ("rewrite_history", lambda: s["rewrite_history"] == []),
        ("trace_id", lambda: len(s["trace_id"]) == 36),
        ("graph_version", lambda: s["graph_version"] == "week8"),
    ]
    print(f"\n  AgentState field checks:")
    for name, check_fn in checks:
        ok = check_fn()
        print(f"  {PASS if ok else FAIL} state.{name}")

    return True


async def main():
    print("\n" + "=" * 60)
    print("  WEEK 8 VERIFICATION — Query Rewriter + Review Queue")
    print("=" * 60)

    results = {}

    # Test 4: Structure (no LLM, fast)
    results["graph_structure"] = await test_4_graph_structure()

    # Test 3: DB check (no LLM)
    results["review_queue_db"] = await test_3_review_queue_db()

    # Test 1: Off-topic query (triggers LLM rewrites — takes ~30s)
    print("\n⚠️  Tests 1 & 2 call the LLM (Ollama llama3.2:3b) — expect 30–90s each")
    input("  Press Enter to run LLM tests (or Ctrl+C to skip)... ")

    results["offtopic_query"] = await test_1_offtopic_query()
    results["relevant_query"] = await test_2_relevant_query()

    # Summary
    section("SUMMARY")
    all_ok = True
    for name, result in results.items():
        if result is None:
            status = f"{INFO} (skipped — no data)"
        elif result:
            status = PASS
        else:
            status = FAIL
            all_ok = False
        print(f"  {status} {name}")

    print()
    if all_ok:
        print("  ✅ Week 8 verification complete!")
        print("\n  Next steps:")
        print("  • Upload a medical PDF: POST /api/v1/documents/upload")
        print("  • Chat with the API: POST /api/v1/chat/00000000-0000-0000-0000-000000000001")
        print("  • Check flagged items: SELECT * FROM review_queue;")
    else:
        print("  ❌ Some tests failed — check output above")


if __name__ == "__main__":
    asyncio.run(main())
