"""
conftest.py — pytest configuration for services/api/tests/

Adds the agent nodes directory to sys.path so test_emergency_classifier.py
can import emergency_keywords without the agent being installed as a package.
"""
import sys
from pathlib import Path

# ── Path setup ─────────────────────────────────────────────────────────────────
# Repo layout:
#   services/
#     agent/nodes/emergency_keywords.py   ← what we need to import
#     api/tests/conftest.py               ← this file
#
_api_tests_dir = Path(__file__).parent
_api_dir = _api_tests_dir.parent
_services_dir = _api_dir.parent
_agent_nodes_dir = _services_dir / "agent" / "nodes"

for p in [str(_api_dir), str(_services_dir / "agent"), str(_agent_nodes_dir)]:
    if p not in sys.path:
        sys.path.insert(0, p)
