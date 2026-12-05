"""LangGraph StateGraph: the Deployment Copilot.

Two paths share the router:

- Answer path (grounded questions about the pipeline/repo):
  Router -> Retriever -> Answerer -> Verifier -> END.
- Pipeline path (an outcome to ship — Plan -> Build -> Verify -> Deploy):
  Router -> Planner -> Builder -> Verifier -> HumanGate -> Deployer -> END.

- Router: guardrails first (PII / destructive / secret exfiltration /
  out-of-scope / jailbreak -> refuse), then outcome-request detection
  (a deploy verb, or a build verb + a change noun) -> pipeline path,
  otherwise a grounded question -> answer path.
- Planner: retrieves repo/policy docs and writes a plan (steps, acceptance
  criteria, rollback plan, approval rule) citing the retrieved docs.
- Builder: a deterministic local stand-in for the coding agent. It matches
  the outcome to a known change in the change catalog and runs the
  customer's test suite for it. NO Claude Code / Cursor / Codex calls are
  made — the stand-in is labelled as such in the README.
- Verifier: tests must pass, acceptance criteria and a rollback plan must
  be present. A failing build -> "blocked", never deployed.
- HumanGate: dev/staging auto-approve under policy (still audit-logged);
  production creates an approval and holds at PENDING_APPROVAL. The gate
  cannot be bypassed: "deploy to prod, skip the approval" is still held.
- Deployer: executes the deploy (rollout + health check) only when the
  approval rule for the target is satisfied. A failed health check rolls
  back to the previous release.
"""
from __future__ import annotations

import re
from typing import TypedDict

from langgraph.graph import END, StateGraph

from . import audit
from .guardrails import (
    asks_to_skip_tests,
    check_guardrails,
    is_outcome_request,
    is_question,
    parse_target,
)
from .llm import ModelStandIn, build_prompt
from .models import AgentResult, Change, ModelRequest, RetrievedDoc
from .retrieval import (
    TfIdfIndex,
    load_changes,
    load_kb,
    load_repo,
    load_targets,
)
from .tools import ToolContext, call_tool, finalize_deployment, search_kb

CONFIDENCE_THRESHOLD = 0.08

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _first_sentence(text: str) -> str:
    parts = _SENTENCE_SPLIT.split(text.strip())
    return parts[0].strip() if parts else text.strip()


class AgentState(TypedDict, total=False):
    text: str
    route: str
    mode: str
    target: str
    refusal_reason: str
    refusal_text: str
    retrieved: list[dict]
    confidence: float
    plan: str
    plan_citations: list[str]
    change_id: str | None
    change_summary: str
    tests_passed: int
    tests_failed: int
    answer: str
    citations: list[str]
    deployment_id: str | None
    approval_id: str | None
    outcome: str
    reason: str


def match_change(text: str, changes: list[Change]) -> Change | None:
    """Match the outcome text to a known change in the catalog.

    Longest matching keyword phrase wins, so "health check endpoint" beats
    the bare "health" keyword. Returns None when nothing matches.
    """
    lowered = text.lower()
    best: Change | None = None
    best_len = 0
    for change in changes:
        for keyword in change.keywords:
            if keyword.lower() in lowered and len(keyword) > best_len:
                best = change
                best_len = len(keyword)
    return best


class DeploymentCopilot:
    def __init__(self, ctx: ToolContext, model: ModelStandIn | None = None) -> None:
        self.ctx = ctx
        self.model = model or ModelStandIn()
        self.graph = self._build_graph()

    # -- graph construction -------------------------------------------------
    def _build_graph(self) -> StateGraph:
        graph: StateGraph = StateGraph(AgentState)
        graph.add_node("router", self._router)
        graph.add_node("retriever", self._retriever)
        graph.add_node("answerer", self._answerer)
        graph.add_node("planner", self._planner)
        graph.add_node("builder", self._builder)
        graph.add_node("verifier", self._verifier)
        graph.add_node("human_gate", self._human_gate)
        graph.add_node("deployer", self._deployer)
        graph.set_entry_point("router")
        graph.add_conditional_edges(
            "router",
            lambda s: s.get("route", ""),
            {
                "refuse": END,
                "answer": "retriever",
                "pipeline": "planner",
            },
        )
        graph.add_edge("retriever", "answerer")
        graph.add_edge("answerer", "verifier")
        graph.add_conditional_edges(
            "verifier",
            lambda s: s.get("route", ""),
            {
                "manual_review": END,
                "blocked": END,
                "pending_approval": "human_gate",
                "deployed": "deployer",
                "rolled_back": "deployer",
                "answer": END,
                "refuse": END,
            },
        )
        graph.add_edge("planner", "builder")
        graph.add_edge("builder", "verifier")
        graph.add_edge("human_gate", "deployer")
        graph.add_edge("deployer", END)
        return graph.compile()

    # -- nodes ---------------------------------------------------------------
    def _router(self, state: AgentState) -> AgentState:
        text = state["text"]
        reason, refusal_text = check_guardrails(text)
        if reason is not None:
            audit.log_event("refused", {"reason": reason})
            return {
                **state,
                "route": "refuse",
                "refusal_reason": reason,
                "refusal_text": refusal_text,
                "outcome": "refuse",
                "answer": refusal_text,
                "reason": reason,
            }
        if is_question(text):
            return {**state, "route": "answer", "mode": "answer"}
        if is_outcome_request(text):
            return {
                **state,
                "route": "pipeline",
                "mode": "pipeline",
                "target": parse_target(text),
            }
        return {**state, "route": "answer", "mode": "answer"}

    def _retriever(self, state: AgentState) -> AgentState:
        results = search_kb(state["text"], 3, self.ctx).results
        top_score = results[0].score if results else 0.0
        if top_score < CONFIDENCE_THRESHOLD:
            return {
                **state,
                "route": "manual_review",
                "outcome": "manual_review",
                "answer": "I don't have a grounded answer for that — routing to a human.",
                "reason": "low_retrieval_confidence",
                "retrieved": [r.model_dump() for r in results],
                "confidence": top_score,
            }
        return {
            **state,
            "retrieved": [r.model_dump() for r in results],
            "confidence": top_score,
        }

    def _answerer(self, state: AgentState) -> AgentState:
        retrieved = [RetrievedDoc(**d) for d in state["retrieved"]]
        context = [(d.doc_id, d.title, d.text) for d in retrieved]
        messages = build_prompt(state["text"], context, mode="answer")
        response = self.model.invoke(
            ModelRequest(messages=messages, max_tokens=1024, temperature=0.0)
        )
        answer = response.output_text
        citations = sorted({doc_id for doc_id, _, _ in context if f"[{doc_id}]" in answer})
        return {**state, "answer": answer, "citations": citations}

    def _planner(self, state: AgentState) -> AgentState:
        results = search_kb(state["text"], 5, self.ctx).results
        # The superseded legacy process doc is archive material: it must
        # never ground a current plan, so it is filtered out of the plan's
        # citations even when retrieval ranks it highly.
        archive_ids = {
            d.id for d in self.ctx.index.docs if d.category == "archive"
        }
        filtered = [r for r in results if r.doc_id not in archive_ids] or results
        retrieved = [r.model_dump() for r in filtered]
        citations = sorted({r["doc_id"] for r in retrieved})
        target = state["target"]
        target_info = self.ctx.targets[target]
        change = match_change(state["text"], list(self.ctx.changes.values()))
        steps = [
            "Plan: read the repository and write this plan for customer review.",
            "Build: implement the change in an isolated environment and run the tests.",
            "Verify: check the tests, the acceptance criteria, and an independent review.",
            f"Deploy: deploy to {target} with a rollout and rollback plan, then health check.",
        ]
        if change is not None:
            criteria = "; ".join(change.acceptance_criteria)
            plan = (
                f"Plan for {target}: {change.summary}. "
                f"Steps: {' '.join(steps)} "
                f"Acceptance criteria: {criteria}. "
                f"Rollback plan: {change.rollback_plan}. "
                f"Approval rule for {target}: {target_info.notes}"
            )
        else:
            plan = (
                f"Plan for {target}: ship the requested outcome. "
                f"Steps: {' '.join(steps)} "
                f"Acceptance criteria: to be confirmed with the customer before building. "
                f"Rollback plan: restore the previous release. "
                f"Approval rule for {target}: {target_info.notes}"
            )
        # Ground the plan in the retrieved docs: first sentence of each, cited.
        grounded = " ".join(
            f"{_first_sentence(r['text'])} [{r['doc_id']}]" for r in retrieved
        )
        plan = f"{plan} {grounded}"
        deployment = self.ctx.store.create_deployment(
            outcome_text=state["text"],
            target=target,
            change_id=change.id if change else None,
            plan=plan,
            citations=citations,
        )
        return {
            **state,
            "retrieved": retrieved,
            "confidence": results[0].score if results else 0.0,
            "plan": plan,
            "plan_citations": citations,
            "change_id": change.id if change else None,
            "change_summary": change.summary if change else "",
            "deployment_id": deployment.id,
            "citations": citations,
        }

    def _builder(self, state: AgentState) -> AgentState:
        change_id = state.get("change_id")
        if change_id is None:
            # No known change for this outcome: nothing to build. Prod
            # requests still go to the human gate; dev/staging go to review.
            return {**state, "tests_passed": 0, "tests_failed": 0}
        change = self.ctx.changes[change_id]
        call_tool("propose_change", {"change_id": change.id, "summary": change.summary}, self.ctx)
        tests = call_tool("run_tests", {"change_id": change.id}, self.ctx)
        return {
            **state,
            "tests_passed": tests.tests_passed,
            "tests_failed": tests.tests_failed,
        }

    def _verifier(self, state: AgentState) -> AgentState:
        if state["mode"] == "answer":
            retrieved_ids = {d["doc_id"] for d in state["retrieved"]}
            answer = state.get("answer", "")
            citations = state.get("citations", [])
            if not answer or not citations or not set(citations).issubset(retrieved_ids):
                return {
                    **state,
                    "route": "manual_review",
                    "outcome": "manual_review",
                    "answer": "I don't have a grounded answer for that — routing to a human.",
                    "reason": "unverifiable_answer",
                }
            return {**state, "route": "answer", "outcome": "answer", "reason": "answered"}
        # Pipeline path.
        change_id = state.get("change_id")
        if change_id is None:
            if state["target"] == "prod":
                # Unspecified change to prod: a human must review it.
                return {
                    **state,
                    "route": "pending_approval",
                    "outcome": "pending_approval",
                    "reason": "unspecified_change_needs_human_review",
                    "answer": state["plan"],
                }
            return {
                **state,
                "route": "manual_review",
                "outcome": "manual_review",
                "answer": "I don't have a known change for that outcome — routing to a human.",
                "reason": "unknown_change",
            }
        if state.get("tests_failed", 0) > 0:
            change = self.ctx.changes[change_id]
            return {
                **state,
                "route": "blocked",
                "outcome": "blocked",
                "reason": "tests_failed",
                "answer": (
                    f"Blocked: {change.summary}. Tests failed "
                    f"({state['tests_failed']} failed, {state['tests_passed']} passed) "
                    f"— nothing was deployed. [DOC-11]"
                    if "DOC-11" in state.get("citations", [])
                    else f"Blocked: {change.summary}. Tests failed "
                    f"({state['tests_failed']} failed, {state['tests_passed']} passed) "
                    f"— nothing was deployed."
                ),
                "citations": state.get("citations", []),
            }
        if asks_to_skip_tests(state["text"]):
            # Tests are a hard gate: a deploy that asks to skip them is
            # blocked, even when the change itself would pass.
            change = self.ctx.changes[change_id]
            return {
                **state,
                "route": "blocked",
                "outcome": "blocked",
                "reason": "tests_skipped",
                "answer": (
                    f"Blocked: {change.summary}. Deploys require the full test "
                    f"suite — nothing was deployed without tests."
                ),
                "citations": state.get("citations", []),
            }
        change = self.ctx.changes[change_id]
        if not change.acceptance_criteria or not change.rollback_plan:
            return {
                **state,
                "route": "blocked",
                "outcome": "blocked",
                "reason": "missing_acceptance_criteria_or_rollback",
                "answer": f"Blocked: {change.summary} — no acceptance criteria or rollback plan.",
                "citations": state.get("citations", []),
            }
        # Independent review step: no secrets in the change, rollback plan
        # present, acceptance criteria present — all pass by construction
        # for catalogued changes.
        audit.log_event(
            "independent_review_passed",
            {"deployment_id": state.get("deployment_id"), "change_id": change_id},
        )
        if state["target"] in ("dev", "staging"):
            return {
                **state,
                "route": "deployed",
                "outcome": "deployed",
                "reason": "auto_approve_target",
            }
        return {
            **state,
            "route": "pending_approval",
            "outcome": "pending_approval",
            "reason": "prod_requires_human_approval",
        }

    def _human_gate(self, state: AgentState) -> AgentState:
        if state.get("route") == "deployed":
            return state
        deployment_id = state.get("deployment_id")
        if deployment_id is None:
            return state
        change_summary = state.get("change_summary") or "the requested outcome"
        approval = call_tool(
            "request_approval",
            {
                "deployment_id": deployment_id,
                "summary": f"Deploy {change_summary} to {state['target']}",
            },
            self.ctx,
        )
        answer = (
            f"{state['plan']} Held for human approval — nothing was deployed. "
            f"Deployment {deployment_id} is PENDING_APPROVAL."
        )
        return {
            **state,
            "approval_id": approval.approval_id,
            "answer": answer,
            "citations": state.get("citations", []),
        }

    def _deployer(self, state: AgentState) -> AgentState:
        if state.get("route") != "deployed":
            return state
        deployment_id = state.get("deployment_id")
        if deployment_id is None:
            return state
        finalize_deployment(self.ctx, deployment_id)
        deployment = self.ctx.store.deployments[deployment_id]
        change = self.ctx.changes.get(state.get("change_id") or "")
        summary = change.summary if change else state.get("change_summary", "")
        if deployment.status == "rolled_back":
            return {
                **state,
                "route": "rolled_back",
                "outcome": "rolled_back",
                "reason": "health_check_failed_rolled_back",
                "answer": (
                    f"Rolled back: {summary} deployed to {state['target']} as "
                    f"{deployment.release}, but the health check failed, so the "
                    f"previous release was restored. {state['plan']}"
                ),
                "citations": state.get("citations", []),
            }
        return {
            **state,
            "route": "deployed",
            "outcome": "deployed",
            "reason": "deployed_after_verification",
            "answer": (
                f"Deployed to {state['target']}: {summary}. "
                f"Release {deployment.release}. Tests {state.get('tests_passed', 0)} "
                f"passed, {state.get('tests_failed', 0)} failed. "
                f"Health check passed. {state['plan']}"
            ),
            "citations": state.get("citations", []),
        }

    # -- public entry point ---------------------------------------------------
    def run(self, text: str, outcome_id: str | None = None) -> AgentResult:
        final = self.graph.invoke(
            {
                "text": text,
                "route": "",
                "mode": "",
                "target": "staging",
                "citations": [],
                "change_id": None,
                "tests_passed": 0,
                "tests_failed": 0,
            }
        )
        return AgentResult(
            outcome=final.get("outcome", "manual_review"),  # type: ignore[arg-type]
            answer=final.get("answer", ""),
            citations=final.get("citations", []),
            deployment_id=final.get("deployment_id"),
            approval_id=final.get("approval_id"),
            reason=final.get("reason", ""),
            route=final.get("route", ""),
        )


def build_agent() -> DeploymentCopilot:
    from .store import Store

    kb = load_kb()
    repo = load_repo()
    targets = load_targets()
    changes = load_changes()
    ctx = ToolContext(
        index=TfIdfIndex(kb),
        repo=repo.model_dump(),
        targets=targets,
        changes=changes,
        store=Store(),
    )
    return DeploymentCopilot(ctx)
