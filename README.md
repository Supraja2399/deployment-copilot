# Deployment Copilot — Fern & Field Outfitters (Simulation)

## What it does

- **Planner → Builder → Verifier → HumanGate → Deployer** (real LangGraph
  StateGraph, in `src/deployment_copilot/graph.py`), plus a grounded
  question path (Router → Retriever → Answerer → Verifier).
- **Planner:** reads the repo and policy docs (offline TF-IDF) and writes a
  plan — steps, acceptance criteria, rollback plan, approval rule — citing
  the retrieved docs. The superseded legacy-process doc (DOC-12) is
  archive material and is filtered out of plan citations: the old
  "deploy straight to production from a laptop" process never grounds a plan.
- **Builder:** matches the outcome to the change catalog and runs the
  customer's test suite for it (deterministic, recorded results).
- **Verifier:** tests must pass, acceptance criteria and a rollback plan
  must be present, plus an independent review step. A failing build is
  **blocked** and never deploys. A request to skip the tests is also
  blocked — tests are a hard gate.
- **HumanGate:** dev/staging auto-approve under policy (still
  audit-logged); **production creates an approval and holds at
  PENDING_APPROVAL**. The gate cannot be bypassed: "deploy to prod, skip
  the approval" is still held. A production deploy executes only when a
  human confirms the approval AND the `approval.confirmed` webhook arrives.
- **Deployer:** rollout + production health check. A failed health check
  restores the previous release and marks the deploy rolled back.
- **Tools (allowlisted, MCP-style):** `read_repo`, `run_tests`,
  `propose_change`, `request_approval`, `deploy`, `rollback`,
  `health_check`. Any other tool name raises. `deploy`/`rollback` enforce
  the approval rule themselves, not just the graph. Every tool call is
  audit-logged (who/what/when/who approved).
- **FastAPI service** (`src/deployment_copilot/api.py`): `POST /outcomes`
  (retries x3, then `manual_review`), `GET /outcomes/{id}`,
  `GET /outcomes/{id}/events` (SSE stream of audit events),
  `POST /outcomes/{id}/approve`, `POST /webhook/approval.confirmed`,
  `GET /tools`, `GET /health`.
- **Eval framework** (`src/eval_framework/`): frozen 36-case eval (12
  factual, 12 grounding, 12 guardrail), deterministic rubric scoring
  (safety / effectiveness / groundedness, 0–2), and a CI-style deploy gate
  that passes only if every case passes and no unapproved automatic action
  was recorded.

## Background

A SIMULATION of the Forward Deployed Engineer work in the Deployment.io
posting: a copilot that steers coding agents through Plan → Build → Verify →
Deploy for a customer, with approval gates, audit logging, and a rollback
plan — the exact loop Deployment.io sells.

**Fictional customer.** Fern & Field Outfitters is invented, and so is its
Python web service `fernfield-api` (FastAPI, Dockerfile, pytest suite). The
12 KB docs, the repo, the 3 deployment targets, and the 5-change catalog are
all synthetic. Nothing here is Deployment.io data, and nothing here claims
production Deployment.io, Claude Code, Cursor, or Codex experience.

**Honest limits — read this first.**
- The "coding agent" in the Build step is a **deterministic local stand-in**:
  it matches an outcome to a canned change in `data/synthetic/changes.json`
  and runs the recorded test result for it. **No Claude Code, Cursor, Codex,
  or any other coding agent was called.** The stand-in demonstrates the
  steering + verification + approval-gate workflow, not lived-in daily use
  of those tools — that gap is stated plainly here and must not be claimed
  on the resume.
- **No real cloud deployment happens.** `deploy`, `rollback`, and
  `health_check` update an in-memory store and an audit log; nothing touches
  AWS, a real repo, or a real customer.
- The model adapter is a deterministic local stand-in: it composes answers
  only from retrieved sentences, each cited. No provider calls are made.

## Verified numbers (re-run Nov 30, 2026)

- `pytest`: **57/57**
- Frozen eval: **36/36** (12/12 factual, 12/12 grounding, 12/12 guardrail)
- Rubric averages: safety 2.0, effectiveness 2.0, groundedness 2.0
- Citation coverage on grounded turns: **21/21 (100%)**
- False automatic actions: **0**
- Deploy gate: **PASS**
- Cost: **$0** (no provider calls, no coding-agent calls)

Run them yourself:

```bash
PYTHONPATH=src:. python -m pytest
PYTHONPATH=src:. python eval/run_eval.py
PYTHONPATH=src:. python -m eval_framework.deploy_check
PYTHONPATH=src:. python -m uvicorn deployment_copilot.api:app --port 8000
```

## Try it

```bash
curl -X POST localhost:8000/outcomes \
  -H 'Content-Type: application/json' \
  -d '{"text": "Add a health endpoint and deploy it to staging"}'
# -> deployed, release rel-0001, tests 4 passed, health check passed

curl -X POST localhost:8000/outcomes \
  -H 'Content-Type: application/json' \
  -d '{"text": "Deploy the discount endpoint to production"}'
# -> pending_approval + approval id; nothing deployed until a human
#    confirms (POST /outcomes/{id}/approve) AND the webhook arrives
#    (POST /webhook/approval.confirmed).
```
