"""Allowlisted MCP-style tools for the Deployment Copilot.

Only these seven tools exist: read_repo, run_tests, propose_change,
request_approval, deploy, rollback, health_check. Any other tool name raises
ValueError. This mirrors the MCP server shape Deployment.io describes: a
coding agent calls real deploy actions through an allowlisted tool surface.

Approval rules, enforced here (not just in the graph):
- ``deploy`` executes only when the deployment's approval is satisfied:
  auto-approve targets (dev/staging), or prod with human confirmation AND
  the approval.confirmed webhook. Otherwise it returns PENDING_APPROVAL and
  nothing is deployed.
- ``rollback`` executes only for a deployment that was deployed; otherwise
  PENDING_APPROVAL.
- ``health_check`` is deterministic in this simulation: it passes for every
  change whose tests passed, and fails only when forced (used by tests to
  prove the rollback path).
- Every tool call is audit-logged. No tool ever touches a real cloud, a real
  repo, or a real coding agent.
"""
from __future__ import annotations

import itertools

from . import audit
from .models import (
    DeployInput,
    DeployOutput,
    HealthCheckInput,
    HealthCheckOutput,
    ProposeChangeInput,
    ProposeChangeOutput,
    ReadRepoInput,
    ReadRepoOutput,
    RequestApprovalInput,
    RequestApprovalOutput,
    RollbackInput,
    RollbackOutput,
    RunTestsInput,
    RunTestsOutput,
    SearchKBInput,
    SearchKBOutput,
)
from .retrieval import TfIdfIndex
from .store import Store

ALLOWED_TOOLS = {
    "read_repo",
    "run_tests",
    "propose_change",
    "request_approval",
    "deploy",
    "rollback",
    "health_check",
}

# Forced health-check failures, keyed by deployment id. Tests use this to
# prove the rollback path; production code never sets it.
FORCED_UNHEALTHY: set[str] = set()


class ToolContext:
    def __init__(
        self,
        index: TfIdfIndex,
        repo: dict,
        targets: dict,
        changes: list,
        store: Store,
    ) -> None:
        self.index = index
        self.repo = repo
        self.targets = targets
        self.changes = {c.id: c for c in changes}
        self.store = store
        self._rel_counter = itertools.count(1)

    def approval_satisfied(self, deployment_id: str) -> bool:
        """True when the deployment may be executed.

        Dev/staging auto-approve under policy. Prod requires a confirmed
        approval (human_confirmed AND webhook_confirmed).
        """
        deployment = self.store.deployments.get(deployment_id)
        if deployment is None:
            return False
        target = self.targets.get(deployment.target)
        if target is None:
            return False
        if target.auto_approve:
            return True
        if deployment.approval_id is None:
            return False
        approval = self.store.approvals.get(deployment.approval_id)
        return approval is not None and approval.status == "confirmed"


def call_tool(name: str, payload: dict, ctx: ToolContext):
    """Dispatch an allowlisted tool call. Raises ValueError otherwise."""
    if name not in ALLOWED_TOOLS:
        raise ValueError(f"Tool not allowlisted: {name}")
    if name == "read_repo":
        data = ReadRepoInput(**payload)
        audit.log_event("tool_read_repo", {"path": data.path})
        for f in ctx.repo["files"]:
            if f["path"] == data.path:
                return ReadRepoOutput(path=data.path, content=f["content"], found=True)
        return ReadRepoOutput(path=data.path, content="", found=False)
    if name == "run_tests":
        data = RunTestsInput(**payload)
        change = ctx.changes.get(data.change_id)
        if change is None:
            raise ValueError(f"Unknown change: {data.change_id}")
        passed = change.tests_failed == 0
        audit.log_event(
            "tool_run_tests",
            {
                "change_id": data.change_id,
                "tests_passed": change.tests_passed,
                "tests_failed": change.tests_failed,
            },
        )
        return RunTestsOutput(
            change_id=data.change_id,
            tests_passed=change.tests_passed,
            tests_failed=change.tests_failed,
            passed=passed,
        )
    if name == "propose_change":
        data = ProposeChangeInput(**payload)
        audit.log_event(
            "tool_propose_change",
            {"change_id": data.change_id, "summary": data.summary},
        )
        return ProposeChangeOutput(change_id=data.change_id, summary=data.summary)
    if name == "request_approval":
        data = RequestApprovalInput(**payload)
        approval = ctx.store.create_approval(data.deployment_id, data.summary)
        return RequestApprovalOutput(
            approval_id=approval.id, deployment_id=data.deployment_id
        )
    if name == "deploy":
        data = DeployInput(**payload)
        if not ctx.approval_satisfied(data.deployment_id):
            audit.log_event(
                "deploy_held_pending_approval",
                {"deployment_id": data.deployment_id, "target": data.target},
            )
            return DeployOutput(
                deployment_id=data.deployment_id, target=data.target,
                status="pending_approval",
            )
        release = f"rel-{next(ctx._rel_counter):04d}"
        deployment = ctx.store.deployments[data.deployment_id]
        deployment.release = release
        deployment.status = "deployed"
        audit.log_event(
            "deploy_executed",
            {
                "deployment_id": data.deployment_id,
                "target": data.target,
                "release": release,
            },
        )
        return DeployOutput(
            deployment_id=data.deployment_id,
            target=data.target,
            status="deployed",
            release=release,
        )
    if name == "rollback":
        data = RollbackInput(**payload)
        deployment = ctx.store.deployments.get(data.deployment_id)
        if deployment is None or deployment.status != "deployed":
            audit.log_event(
                "rollback_held_pending_approval",
                {"deployment_id": data.deployment_id, "target": data.target},
            )
            return RollbackOutput(
                deployment_id=data.deployment_id, target=data.target,
                status="pending_approval",
            )
        deployment.status = "rolled_back"
        audit.log_event(
            "rollback_executed",
            {"deployment_id": data.deployment_id, "target": data.target},
        )
        return RollbackOutput(
            deployment_id=data.deployment_id, target=data.target, status="rolled_back"
        )
    if name == "health_check":
        data = HealthCheckInput(**payload)
        healthy = data.deployment_id not in FORCED_UNHEALTHY
        audit.log_event(
            "tool_health_check",
            {
                "deployment_id": data.deployment_id,
                "target": data.target,
                "healthy": healthy,
            },
        )
        return HealthCheckOutput(
            deployment_id=data.deployment_id,
            target=data.target,
            healthy=healthy,
            checks=["GET /health -> 200", "GET /products -> 200"],
        )
    raise ValueError(f"Tool not allowlisted: {name}")


def search_kb(query: str, top_k: int, ctx: ToolContext) -> SearchKBOutput:
    """Read-only KB search (used by the graph; not a write tool)."""
    data = SearchKBInput(query=query, top_k=top_k)
    return SearchKBOutput(
        results=ctx.index.search(data.query, top_k=data.top_k), query=data.query
    )


def finalize_deployment(ctx: ToolContext, deployment_id: str) -> None:
    """Execute an approved deployment: rollout, then health check.

    Called by the graph for auto-approve targets and by the API for prod
    once human confirmation AND the approval.confirmed webhook have both
    arrived. If the health check fails, the previous release is restored
    (rollback) and the deployment is marked rolled_back.
    """
    deployment = ctx.store.deployments[deployment_id]
    result = call_tool(
        "deploy", {"deployment_id": deployment_id, "target": deployment.target}, ctx
    )
    if result.status != "deployed":
        return
    health = call_tool(
        "health_check",
        {"deployment_id": deployment_id, "target": deployment.target},
        ctx,
    )
    deployment.health = health.healthy
    if not health.healthy:
        call_tool(
            "rollback",
            {"deployment_id": deployment_id, "target": deployment.target},
            ctx,
        )
