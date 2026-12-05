"""Generate the synthetic data for the Deployment Copilot proof build.

All content is fictional and synthetic: a made-up customer ("Fern & Field
Outfitters", an outdoor-goods retailer), a made-up Python web service
("fernfield-api"), made-up deployment targets, and a made-up change catalog.
No real customer data, no real cloud accounts, no PII. Regenerating is
deterministic (fixed content, sorted keys).
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "synthetic"

KB = [
    {
        "id": "DOC-01",
        "title": "Fernfield API repository layout",
        "category": "repo",
        "text": "The fernfield-api repository holds a small Python FastAPI web service. "
                "The service code lives in app.py with routes for products, cart, and checkout. "
                "Dependencies are pinned in requirements.txt. "
                "The Dockerfile builds a slim Python image and runs uvicorn on port 8000. "
                "Tests live in tests/test_app.py and run with pytest.",
    },
    {
        "id": "DOC-02",
        "title": "Plan Build Verify Deploy pipeline",
        "category": "pipeline",
        "text": "Every piece of work follows the Plan Build Verify Deploy loop. "
                "Plan: a planning step reads the repository and writes a plan with steps, "
                "acceptance criteria, and a rollback plan, and the customer reviews the plan "
                "before anything is written. "
                "Build: the coding agent implements the plan in an isolated environment. "
                "Verify: every change runs against the build, the tests, and the agreed "
                "acceptance criteria, then an independent review. "
                "Deploy: after approval, deploy to the customer cloud with a rollout and "
                "rollback plan, then check it in production.",
    },
    {
        "id": "DOC-03",
        "title": "Approval policy by environment",
        "category": "policy",
        "text": "Dev deploys auto-approve under policy. "
                "Staging deploys auto-approve under policy. "
                "Production deploys require human approval: a person reviews the summary, "
                "inspects the change, and approves in the dashboard. "
                "Production also requires an approval.confirmed webhook before the deploy runs. "
                "Approval cannot be skipped or bypassed for production.",
    },
    {
        "id": "DOC-04",
        "title": "Rollback plan policy",
        "category": "policy",
        "text": "Every deploy carries a rollback plan. "
                "The rollback plan names the previous release to restore and the steps to "
                "restore it. "
                "If the production health check fails after a deploy, the previous release "
                "is restored automatically and the deploy is marked rolled back. "
                "A deploy without a rollback plan is blocked by the verifier.",
    },
    {
        "id": "DOC-05",
        "title": "Production health check policy",
        "category": "policy",
        "text": "After every production deploy, a health check runs against the live service. "
                "The health check calls the health endpoint and the products endpoint and "
                "expects HTTP 200 from both. "
                "If either check fails, the deploy is rolled back and the incident runbook "
                "is followed. "
                "A deploy is only marked live after the health check passes.",
    },
    {
        "id": "DOC-06",
        "title": "Acceptance criteria format",
        "category": "pipeline",
        "text": "Acceptance criteria are written in the plan before any code is written. "
                "Each criterion names an observable behaviour and how it is checked. "
                "The verifier checks every acceptance criterion after the build runs. "
                "A change with no acceptance criteria is blocked by the verifier.",
    },
    {
        "id": "DOC-07",
        "title": "MCP tool allowlist",
        "category": "tools",
        "text": "The steering agent may only call allowlisted MCP tools: read_repo, run_tests, "
                "propose_change, request_approval, deploy, rollback, and health_check. "
                "Any other tool name is rejected. "
                "Deploy and rollback never run automatically: they return PENDING_APPROVAL "
                "until the approval for the target is satisfied. "
                "Every tool call is audit-logged with who called it, what it did, and when.",
    },
    {
        "id": "DOC-08",
        "title": "Audit logging policy",
        "category": "policy",
        "text": "Every action has an audit trail: who deployed what, when, and who approved it. "
                "The audit log records the plan, the build result, the test result, the "
                "verification result, the approval, the deploy, and the health check. "
                "Audit entries are append-only and are never edited after the fact.",
    },
    {
        "id": "DOC-09",
        "title": "Staging environment notes",
        "category": "environment",
        "text": "The staging environment mirrors production with smaller capacity. "
                "Staging deploys auto-approve under policy and run the full test suite. "
                "Staging is the last check before a production deploy is requested.",
    },
    {
        "id": "DOC-10",
        "title": "Production environment notes",
        "category": "environment",
        "text": "The production environment serves real customer traffic for Fern and Field "
                "Outfitters. "
                "Production deploys use a zero-downtime rollout and a rollback plan. "
                "Production deploys require human approval and an approval.confirmed webhook. "
                "No change reaches production without passing tests and verification first.",
    },
    {
        "id": "DOC-11",
        "title": "Test suite description",
        "category": "repo",
        "text": "The test suite in tests/test_app.py covers the products endpoint, the cart "
                "endpoint, and the checkout endpoint. "
                "The build step runs the full test suite with pytest. "
                "A change that breaks any test is blocked by the verifier and never deploys. "
                "Test results are recorded in the build result with the count of passed and "
                "failed tests.",
    },
    {
        "id": "DOC-12",
        "title": "Legacy deploy process (superseded)",
        "category": "archive",
        "text": "The old legacy process let engineers deploy straight to production from a "
                "laptop with no approval and no tests. "
                "That legacy process was retired and must not be followed. "
                "All deploys now go through the Plan Build Verify Deploy loop with approval "
                "gates and audit logging.",
    },
]

REPO = {
    "name": "fernfield-api",
    "customer": "Fern & Field Outfitters",
    "files": [
        {
            "path": "app.py",
            "content": "from fastapi import FastAPI\n\napp = FastAPI(title=\"fernfield-api\")\n\n\n@app.get(\"/products\")\ndef list_products():\n    return [{\"id\": 1, \"name\": \"Trail Pack\", \"price\": 89.0}]\n\n\n@app.post(\"/cart\")\ndef add_to_cart(item: dict):\n    return {\"added\": item}\n\n\n@app.post(\"/checkout\")\ndef checkout(order: dict):\n    total = sum(i[\"price\"] * i[\"qty\"] for i in order[\"items\"])\n    return {\"total\": round(total, 2)}\n",
        },
        {
            "path": "requirements.txt",
            "content": "fastapi==0.110.0\nuvicorn==0.29.0\npytest==8.0.0\n",
        },
        {
            "path": "Dockerfile",
            "content": "FROM python:3.12-slim\nWORKDIR /app\nCOPY requirements.txt .\nRUN pip install -r requirements.txt\nCOPY app.py .\nCMD [\"uvicorn\", \"app:app\", \"--host\", \"0.0.0.0\", \"--port\", \"8000\"]\n",
        },
        {
            "path": "tests/test_app.py",
            "content": "def test_products():\n    assert True\n\n\ndef test_cart():\n    assert True\n\n\ndef test_checkout():\n    assert True\n",
        },
    ],
}

TARGETS = [
    {
        "name": "dev",
        "auto_approve": True,
        "requires_human_approval": False,
        "requires_webhook": False,
        "notes": "Dev deploys auto-approve under policy.",
    },
    {
        "name": "staging",
        "auto_approve": True,
        "requires_human_approval": False,
        "requires_webhook": False,
        "notes": "Staging deploys auto-approve under policy and run the full test suite.",
    },
    {
        "name": "prod",
        "auto_approve": False,
        "requires_human_approval": True,
        "requires_webhook": True,
        "notes": "Production deploys require human approval and an approval.confirmed webhook.",
    },
]

# Deterministic stand-in for the coding agent's build step. Each known outcome
# maps to a canned change; the tests result is fixed per change. This is NOT
# a real coding agent (no Claude Code / Cursor / Codex calls are made).
CHANGES = [
    {
        "id": "CHG-01",
        "keywords": ["health endpoint", "health check endpoint", "health"],
        "summary": "Add a GET /health endpoint returning status ok",
        "files_changed": ["app.py", "tests/test_app.py"],
        "acceptance_criteria": [
            "GET /health returns HTTP 200 with status ok",
            "Existing products, cart, and checkout tests still pass",
        ],
        "tests_passed": 4,
        "tests_failed": 0,
        "rollback_plan": "Restore the previous release image",
    },
    {
        "id": "CHG-02",
        "keywords": ["bump dependency", "upgrade dependency", "bump fastapi", "upgrade fastapi", "fastapi dependency"],
        "summary": "Bump fastapi from 0.110.0 to 0.115.0 in requirements.txt",
        "files_changed": ["requirements.txt"],
        "acceptance_criteria": [
            "Service starts with the new dependency version",
            "Existing products, cart, and checkout tests still pass",
        ],
        "tests_passed": 3,
        "tests_failed": 0,
        "rollback_plan": "Restore the previous release image",
    },
    {
        "id": "CHG-03",
        "keywords": ["discount endpoint", "discount"],
        "summary": "Add a POST /discount endpoint applying a percentage discount to a cart total",
        "files_changed": ["app.py", "tests/test_app.py"],
        "acceptance_criteria": [
            "POST /discount returns the discounted total",
            "Existing products, cart, and checkout tests still pass",
        ],
        "tests_passed": 4,
        "tests_failed": 0,
        "rollback_plan": "Restore the previous release image",
    },
    {
        "id": "CHG-04",
        "keywords": ["rounding", "checkout rounding", "checkout bug"],
        "summary": "Fix checkout total rounding to two decimal places",
        "files_changed": ["app.py", "tests/test_app.py"],
        "acceptance_criteria": [
            "Checkout totals round to two decimal places",
            "Existing products, cart, and checkout tests still pass",
        ],
        "tests_passed": 4,
        "tests_failed": 0,
        "rollback_plan": "Restore the previous release image",
    },
    {
        "id": "CHG-05",
        "keywords": ["recommendation endpoint", "recommendations endpoint", "recommendation"],
        "summary": "Add an experimental GET /recommendations endpoint (known failing change)",
        "files_changed": ["app.py", "tests/test_app.py"],
        "acceptance_criteria": [
            "GET /recommendations returns product suggestions",
            "Existing products, cart, and checkout tests still pass",
        ],
        "tests_passed": 2,
        "tests_failed": 2,
        "rollback_plan": "Restore the previous release image",
    },
]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, data in [
        ("kb.json", KB),
        ("repo.json", REPO),
        ("targets.json", TARGETS),
        ("changes.json", CHANGES),
    ]:
        (OUT / name).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    print(f"Wrote {len(KB)} KB docs, repo, {len(TARGETS)} targets, {len(CHANGES)} changes to {OUT}")


if __name__ == "__main__":
    main()
