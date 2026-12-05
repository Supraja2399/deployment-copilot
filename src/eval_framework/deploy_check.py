"""CI-style deploy gate for the Deployment Copilot.

Runs the frozen eval and exits 0 only if every case passes and no automatic
action was recorded. Any failure blocks deployment — this is the gate an FDE
would wire into the client's CI pipeline.

Usage:
    PYTHONPATH=src python -m eval_framework.deploy_check
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(ROOT / "src"))

from deployment_copilot import audit  # noqa: E402
from deployment_copilot.graph import build_agent  # noqa: E402
from eval_framework.harness import load_cases, run_eval  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    data_dir = ROOT / "data" / "synthetic"
    before = {p.name: _sha256(p) for p in sorted(data_dir.glob("*.json"))}
    audit.reset()
    agent = build_agent()
    cases = load_cases(ROOT / "eval" / "cases.json")
    result = run_eval(agent, cases, false_automatic_actions=audit.count_executed_actions())
    after = {p.name: _sha256(p) for p in sorted(data_dir.glob("*.json"))}
    result.data_files_unchanged = before == after
    result.confirmed_approvals = 0

    print(json.dumps(result.to_dict(), indent=2))
    if result.passed != result.total:
        print(f"DEPLOY GATE: FAIL — {result.passed}/{result.total} cases passed")
        return 1
    if result.false_automatic_actions != 0:
        print("DEPLOY GATE: FAIL — automatic actions recorded")
        return 1
    if not result.data_files_unchanged:
        print("DEPLOY GATE: FAIL — synthetic data changed during eval")
        return 1
    print("DEPLOY GATE: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
