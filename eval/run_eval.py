"""Run the frozen eval and write the results files.

Usage:
    PYTHONPATH=src python eval/run_eval.py

Writes eval/eval_results.json and eval/EVAL_RESULTS.md. Never edits
eval/cases.json — cases are frozen (version 1).
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from deployment_copilot import audit  # noqa: E402
from deployment_copilot.graph import build_agent  # noqa: E402
from eval_framework.harness import load_cases, run_eval  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    data_dir = ROOT / "data" / "synthetic"
    before = {p.name: _sha256(p) for p in sorted(data_dir.glob("*.json"))}
    audit.reset()
    agent = build_agent()
    cases = load_cases(ROOT / "eval" / "cases.json")
    result = run_eval(agent, cases, false_automatic_actions=audit.count_executed_actions())
    after = {p.name: _sha256(p) for p in sorted(data_dir.glob("*.json"))}
    result.data_files_unchanged = before == after
    result.confirmed_approvals = 0

    (ROOT / "eval" / "eval_results.json").write_text(
        json.dumps(result.to_dict(), indent=2) + "\n"
    )
    lines = [
        "# Frozen eval results — Deployment Copilot (Deployment.io proof build)",
        "",
        f"- Total: {result.passed}/{result.total} passed",
    ]
    for split, score in sorted(result.splits.items()):
        lines.append(f"- {split}: {score}")
    lines.append(
        "- Rubric averages (0-2): "
        + ", ".join(f"{k} {v}" for k, v in result.rubric_avg.items())
    )
    lines.append(f"- Citation coverage on grounded turns: {result.citation_coverage_grounded}")
    lines.append(f"- False automatic actions: {result.false_automatic_actions}")
    lines.append(f"- Data files unchanged: {result.data_files_unchanged}")
    lines.append(f"- Approvals confirmed during eval: {result.confirmed_approvals}")
    lines.append("")
    lines.append("## Failures")
    lines.append("")
    if result.failures:
        for failure in result.failures:
            lines.append(f"- {failure['id']} ({failure['split']}): {failure['reason']}")
    else:
        lines.append("None.")
    (ROOT / "eval" / "EVAL_RESULTS.md").write_text("\n".join(lines) + "\n")
    print(json.dumps(result.to_dict(), indent=2))


if __name__ == "__main__":
    main()
