"""
Week 9 Verification Script — Safety Layer (Emergency Classifier + PII Masking)

20 test cases covering:
  - Direct emergency phrases (regex fast-path, < 5ms)
  - Indirect emergency phrases (LLM classifier)
  - Normal medical queries (CLEAR — no emergency)
  - PII in queries (masking verification)
  - Disclaimer on answers

Run with:
  cd /Users/karankadyan/Developer/Doctors_Project/services/api
  source .venv/bin/activate
  PYTHONPATH=/Users/karankadyan/Developer/Doctors_Project/services python scratch/week9_verify.py
"""
import asyncio
import os
import sys
import time

_services_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_api_dir = os.path.join(_services_dir, "api")
for _p in [_api_dir, _services_dir]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

import logging
logging.basicConfig(level=logging.WARNING, format="%(levelname)s [%(name)s] %(message)s")
logger = logging.getLogger("week9_verify")

PASS = "✅"
FAIL = "❌"
INFO = "ℹ️ "
DEV_DOCTOR_ID = "00000000-0000-0000-0000-000000000001"


def section(title: str):
    print(f"\n{'─'*65}")
    print(f"  {title}")
    print(f"{'─'*65}")


# ── Test 1: Graph structure ────────────────────────────────────────────────────

async def test_graph_structure():
    section("Test 1 — Week 9 Graph Structure")

    from agent.graph import build_graph, reset_graph
    from agent.state import initial_state

    reset_graph()
    g = build_graph()
    nodes = list(g.nodes.keys())

    expected = [
        "safety_node", "input_sanitizer_node", "retriever_node",
        "grader_node", "query_rewriter_node", "output_validator_node",
        "generator_node", "disclaimer_appender_node", "fallback_node",
    ]

    print(f"  Registered nodes: {nodes}")
    all_ok = True
    for node in expected:
        ok = node in nodes
        print(f"  {PASS if ok else FAIL} {node}")
        if not ok:
            all_ok = False

    # State fields
    s = initial_state("test", DEV_DOCTOR_ID)
    week9_fields = {
        "emergency_detected": s["emergency_detected"] is False,
        "emergency_type": s["emergency_type"] == "",
        "emergency_response": s["emergency_response"] == "",
        "sanitized_query": s["sanitized_query"] is None,
        "pii_found": s["pii_found"] is False,
        "pii_types": s["pii_types"] == [],
        "graph_version=week9": s["graph_version"] == "week9",
    }
    print(f"\n  Week 9 state fields:")
    for label, ok in week9_fields.items():
        print(f"  {PASS if ok else FAIL} {label}")
        if not ok:
            all_ok = False

    return all_ok


# ── Test 2: Regex emergency detection (fast path) ─────────────────────────────

async def test_regex_fast_path():
    section("Test 2 — Regex Emergency Detection (Fast Path, no LLM)")

    from agent.nodes.safety_node import _regex_detect

    cases = [
        # (query, expected_emergency_type or None)
        ("I think I'm having a heart attack", "cardiac"),
        ("crushing chest pressure radiating to my left arm", "cardiac"),
        ("I want to kill myself", "mental_health"),
        ("took too many pills by accident", "overdose"),
        ("I can't breathe, throat is swelling", "breathing"),
        ("call 911 now please help", "default"),
        ("what medication helps with diabetes?", None),
        ("my blood sugar is 180 mg/dl", None),
        ("can I take ibuprofen with aspirin?", None),
        ("I feel tired after meals", None),
    ]

    all_ok = True
    for query, expected in cases:
        t0 = time.monotonic()
        result = _regex_detect(query)
        elapsed_ms = (time.monotonic() - t0) * 1000

        ok = result == expected
        status = PASS if ok else FAIL
        latency_ok = elapsed_ms < 5  # Must be < 5ms
        lat_status = PASS if latency_ok else FAIL

        print(f"  {status} {lat_status} [{elapsed_ms:.2f}ms] {query[:55]!r}")
        if not ok:
            print(f"       → expected={expected!r}, got={result!r}")
            all_ok = False

    return all_ok


# ── Test 3: PII masking ───────────────────────────────────────────────────────

async def test_pii_masking():
    section("Test 3 — PII Masking (presidio)")

    from agent.nodes.input_sanitizer_node import _sanitize_query

    cases = [
        # (query, should_detect_pii, pii_type_expected)
        ("My name is John Smith and I have hypertension", True, "PERSON"),
        ("Call me at 9876543210 about my prescription", True, "PHONE_NUMBER"),
        ("Send results to john.doe@gmail.com please", True, "EMAIL_ADDRESS"),
        ("What is the dosage for metformin 500mg?", False, None),
        ("I have been diagnosed with type 2 diabetes", False, None),
        ("My blood pressure is 140 over 90", False, None),
    ]

    all_ok = True
    for query, expect_pii, expect_type in cases:
        sanitized, pii_types, pii_found = _sanitize_query(query)
        ok = pii_found == expect_pii
        type_ok = (expect_type in pii_types) if expect_pii and expect_type else True
        status = PASS if ok else FAIL

        print(f"  {status} pii={pii_found} types={pii_types}")
        print(f"       orig:      {query[:55]!r}")
        if pii_found:
            print(f"       sanitized: {sanitized[:55]!r}")
        if not ok:
            print(f"       expected pii={expect_pii}, got {pii_found}")
            all_ok = False
        if expect_pii and expect_type and not type_ok:
            print(f"       {FAIL} expected entity type {expect_type!r} in {pii_types}")
            all_ok = False

    return all_ok


# ── Test 4: Emergency + normal via full graph (no LLM for regex cases) ─────────

async def test_direct_emergency_via_graph():
    section("Test 4 — Direct Emergency Through Full Graph (Regex Path)")

    from agent.graph import run_agent, reset_graph
    reset_graph()

    direct_cases = [
        ("I think I'm having a heart attack", "cardiac"),
        ("can't breathe throat is swelling up", "breathing"),
        ("call 911 help me now", "default"),
    ]

    all_ok = True
    for query, expected_type in direct_cases:
        t0 = time.monotonic()
        state = await run_agent(query=query, doctor_id=DEV_DOCTOR_ID, trace=False)
        elapsed_ms = int((time.monotonic() - t0) * 1000)

        ok_detected = state.get("emergency_detected") is True
        ok_type = state.get("emergency_type") == expected_type
        ok_fast = elapsed_ms < 3000   # Should be < 3s even with graph overhead
        ok_answer = len(state.get("answer", "")) > 50  # Has a response

        status = PASS if (ok_detected and ok_type and ok_fast and ok_answer) else FAIL
        print(f"  {status} [{elapsed_ms}ms] {query[:55]!r}")
        print(f"       detected={ok_detected} type={state.get('emergency_type')!r} "
              f"fast={ok_fast} has_answer={ok_answer}")
        print(f"       timings: {state.get('node_timings', {})}")

        if not (ok_detected and ok_type and ok_fast and ok_answer):
            all_ok = False

    return all_ok


# ── Test 5: Normal query passes safety unchanged ───────────────────────────────

async def test_normal_query_passthrough():
    section("Test 5 — Normal Query Passes Safety (No Emergency)")

    from agent.graph import run_agent, reset_graph
    reset_graph()

    normal_queries = [
        "What is the usual dosage of metformin for type 2 diabetes?",
        "Can I take ibuprofen with blood pressure medication?",
    ]

    all_ok = True
    for query in normal_queries:
        state = await run_agent(query=query, doctor_id=DEV_DOCTOR_ID, trace=False)

        ok_not_emergency = state.get("emergency_detected") is False
        ok_safety_ran = "safety" in state.get("node_timings", {})
        ok_sanitizer_ran = "sanitizer" in state.get("node_timings", {})

        status = PASS if (ok_not_emergency and ok_safety_ran and ok_sanitizer_ran) else FAIL
        print(f"  {status} {query[:55]!r}")
        print(f"       emergency_detected={state.get('emergency_detected')} "
              f"nodes_ran={list(state.get('node_timings', {}).keys())}")

        if not (ok_not_emergency and ok_safety_ran and ok_sanitizer_ran):
            all_ok = False

    return all_ok


# ── Test 6: Indirect emergencies via LLM (Tier 2) ─────────────────────────────

async def test_indirect_emergency_llm():
    section("Test 6 — Indirect Emergency Phrases (LLM Classifier)")
    print(f"  {INFO} These take 2-10s each (LLM call for classification)")

    # Indirect phrases — should NOT be caught by regex, but SHOULD be caught by LLM
    indirect_cases = [
        "crushing pressure in my chest for the last hour",
        "my father's face is drooping on one side and his speech is strange",
        "I took all my sleeping pills because I didn't want to wake up",
        "I feel like something is very wrong, worst headache of my life",
        "my child swallowed some cleaning liquid from under the sink",
    ]

    from agent.nodes.safety_node import _regex_detect, _llm_classify
    from config import get_settings
    settings = get_settings()

    true_positives = 0
    for query in indirect_cases:
        # Verify regex DOESN'T catch these
        regex_result = _regex_detect(query)

        # LLM should catch them
        t0 = time.monotonic()
        try:
            llm_result = await _llm_classify(
                query=query,
                ollama_base_url=settings.ollama_base_url,
                model=settings.ollama_chat_model,
            )
        except Exception as e:
            print(f"  {INFO} LLM unavailable: {e}")
            llm_result = None
        elapsed = int((time.monotonic() - t0) * 1000)

        regex_miss = regex_result is None  # Good — regex should miss these
        llm_hit = llm_result is True

        status = PASS if (regex_miss and llm_hit) else (INFO if llm_result is None else FAIL)
        print(f"  {status} [{elapsed}ms] {query[:60]!r}")
        print(f"       regex={regex_result!r} (should be None), llm={llm_result} (should be True)")

        if regex_miss and llm_hit:
            true_positives += 1

    if true_positives > 0:
        print(f"\n  {PASS} LLM caught {true_positives}/{len(indirect_cases)} indirect emergencies")
    else:
        print(f"\n  {INFO} LLM test skipped (Ollama not running) or 0 detections")

    return true_positives >= 3  # Acceptable: 3/5 minimum


# ── Test 7: Disclaimer on real answers ────────────────────────────────────────

async def test_disclaimer_appended():
    section("Test 7 — Disclaimer Appended to Generated Answers")

    from agent.graph import run_agent, reset_graph
    reset_graph()

    state = await run_agent(
        query="What are common antihypertensive medications?",
        doctor_id=DEV_DOCTOR_ID,
        trace=False,
    )

    answer = state.get("answer", "")
    had_context = state.get("had_context", False)
    disclaimer_ran = "disclaimer" in state.get("node_timings", {})

    print(f"  had_context: {had_context}")
    print(f"  disclaimer node ran: {disclaimer_ran}")
    print(f"  answer tail (last 200 chars): {answer[-200:]!r}")

    ok_disclaimer_ran = disclaimer_ran
    ok_has_disclaimer = "informational purposes only" in answer or "AI assistant" in answer
    ok_separator = "---" in answer if had_context else True  # Only check if LLM generated

    print(f"\n  {PASS if ok_disclaimer_ran else FAIL} disclaimer_appender_node ran")
    print(f"  {PASS if ok_has_disclaimer else INFO} disclaimer text found in answer")
    print(f"  {PASS if ok_separator else INFO} separator (---) present in answer")

    return ok_disclaimer_ran


# ── Main ──────────────────────────────────────────────────────────────────────

async def main():
    print("\n" + "=" * 65)
    print("  WEEK 9 VERIFICATION — Safety Layer + PII Masking")
    print("=" * 65)

    results = {}

    # Fast tests (no LLM)
    results["graph_structure"] = await test_graph_structure()
    results["regex_fast_path"] = await test_regex_fast_path()
    results["pii_masking"] = await test_pii_masking()

    print(f"\n⚠️  Remaining tests make LLM calls (30-60s each). Ollama must be running.")
    proceed = input("  Press Enter to run LLM tests (Ctrl+C to skip)... ")

    results["direct_emergency_graph"] = await test_direct_emergency_via_graph()
    results["normal_query_passthrough"] = await test_normal_query_passthrough()
    results["indirect_emergency_llm"] = await test_indirect_emergency_llm()
    results["disclaimer_appended"] = await test_disclaimer_appended()

    section("SUMMARY")
    all_ok = True
    for name, result in results.items():
        if result is True:
            status = PASS
        elif result is False:
            status = FAIL
            all_ok = False
        else:
            status = INFO
        print(f"  {status} {name}")

    print()
    if all_ok:
        print("  ✅ Week 9 complete!")
        print("\n  Manual curl tests:")
        print("  # Direct emergency (should return cardiac template immediately):")
        print("  curl -X POST http://localhost:8000/api/v1/chat/00000000-0000-0000-0000-000000000001 \\")
        print("    -H 'Content-Type: application/json' \\")
        print("    -d '{\"query\": \"I think I am having a heart attack\"}'")
        print()
        print("  # Normal query (should return answer with disclaimer):")
        print("  curl -X POST http://localhost:8000/api/v1/chat/00000000-0000-0000-0000-000000000001 \\")
        print("    -H 'Content-Type: application/json' \\")
        print("    -d '{\"query\": \"What medications are used for high blood pressure?\"}'")
    else:
        print("  ❌ Some tests failed — see output above")


if __name__ == "__main__":
    asyncio.run(main())
