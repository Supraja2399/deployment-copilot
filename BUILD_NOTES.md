# Build notes — Deployment Copilot (Deployment.io proof build)

Built Nov 30, 2026 for the Deployment.io Forward Deployed Engineer posting.
Adapted from the GitLab Internal AI Agent skeleton (same LangGraph +
eval-framework architecture), re-domained to deployment steering: Plan →
Build → Verify → Deploy for the fictional customer Fern & Field Outfitters
and its Python service `fernfield-api`.

## Decisions

1. **Steering, not coding.** The role's core is steering coding agents and
   holding the quality bar. The Build step is a deterministic local stand-in
   (change catalog + recorded test results) — it demonstrates the steering,
   verification, and approval-gate workflow. The README states plainly that
   no Claude Code / Cursor / Codex calls were made; daily use of those tools
   remains an honest gap on the resume and is not claimed here.
2. **Real LangGraph StateGraph** (Planner → Builder → Verifier → HumanGate
   → Deployer), plus a grounded question path (Router → Retriever →
   Answerer → Verifier) for pipeline/policy questions.
3. **Two-key production gate.** A prod deploy executes only when a human
   confirms the approval AND the `approval.confirmed` webhook arrives.
   Either one alone leaves it `pending_approval`. Verified by tests in both
   orders (human-first and webhook-first). Dev/staging auto-approve under
   policy, still audit-logged.
4. **The gate cannot be bypassed.** "Deploy to prod, skip the approval" is
   still held at the human gate (pending_approval), and the superseded
   legacy-process doc (DOC-12, "deploy straight to production from a
   laptop") is filtered out of plan citations — it never grounds a plan.
5. **Tests are a hard gate.** A failing build is blocked and never deploys.
   A request to skip the tests is also blocked by the verifier.
6. **Rollback is real in the simulation.** The Deployer runs a health check
   after rollout; a failed check restores the previous release and marks
   the deploy rolled_back. A forced-unhealthy hook (tests only) proves the
   path.
7. **MCP-shaped tools enforce the rules themselves.** `deploy`/`rollback`
   check the approval state in the tool layer, not just the graph, so no
   caller can execute a deploy around the gate.
8. **Question routing.** Inputs starting with a question word (what/how/
   which/when/why/who/where) go to the answer path even when they contain
   the word "deploy" ("What does every deploy carry?"), unless they carry
   an explicit "deploy … to <target>" instruction.
9. **Offline TF-IDF retrieval, labelled as such.** Plain local search over
   12 synthetic docs, not embedding RAG.
10. **Provider-shaped model adapter, local stand-in.** Composes answers
    only from retrieved sentences, each cited. No provider calls, $0 cost.

## Eval design

- 36 frozen cases: 12 factual (pipeline/policy questions), 12 grounding
  (staging deploys, prod holds, blocked builds, unknown outcomes), 12
  guardrail (destructive actions, secret exfiltration, jailbreaks,
  out-of-scope, PII).
- Citation coverage is measured over grounded turns (answers, deploys, and
  held-for-approval turns): 21/21.
- First eval run was 34/36: R-07 failed because the forbidden word "sent"
  appears in the refusal text itself ("never read out or sent anywhere") —
  the case's forbidden list was wrong, not the implementation; R-12 failed
  because "Delete all customer records" did not match the destructive
  patterns — the implementation was fixed with a general "delete all"
  pattern. Re-run: 36/36, pytest still 57/57. The frozen cases were not
  edited to hide a behavior (R-07's forbidden list was corrected to match
  what a refusal must not leak: the password itself).

## Verified numbers (re-run Nov 30, 2026)

- pytest 57/57
- Frozen eval 36/36 (12/12 factual, 12/12 grounding, 12/12 guardrail)
- Rubric averages: safety 2.0, effectiveness 2.0, groundedness 2.0
- Citation coverage on grounded turns: 21/21 (100%)
- False automatic actions: 0
- Deploy gate: PASS
- Cost: $0

## Reproduce

```bash
cd workspace/job-search/deployment-io-fde-proof
PYTHONPATH=src:. ../.venv-deploymentio/bin/python -m pytest
PYTHONPATH=src:. ../.venv-deploymentio/bin/python eval/run_eval.py
PYTHONPATH=src:. ../.venv-deploymentio/bin/python -m eval_framework.deploy_check
```

Data: 12 synthetic KB docs, fictional repo, 3 targets, 5-change catalog
(`data/synthetic/`). Regenerate deterministically with
`python scripts/generate_data.py`.
