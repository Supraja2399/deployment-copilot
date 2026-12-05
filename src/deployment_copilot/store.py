"""In-memory store for deployments and approvals.

A production deployment goes live only when BOTH happen: a human confirms
the approval AND the approval.confirmed webhook arrives. Either one alone is
not enough. Dev/staging deployments auto-approve under policy (still
audit-logged).

This store is a pure state machine: it never executes a deploy itself. The
graph (auto-approve targets) and the API (prod, after both confirmations)
own execution, via ``finalize_deployment`` in the tools module.
"""
from __future__ import annotations

import itertools

from . import audit
from .models import Approval, Deployment


class Store:
    def __init__(self) -> None:
        self.deployments: dict[str, Deployment] = {}
        self.approvals: dict[str, Approval] = {}
        self._dep_counter = itertools.count(1)
        self._appr_counter = itertools.count(1)

    def reset(self) -> None:
        self.deployments.clear()
        self.approvals.clear()
        self._dep_counter = itertools.count(1)
        self._appr_counter = itertools.count(1)

    def create_deployment(
        self,
        outcome_text: str,
        target: str,
        change_id: str | None,
        plan: str,
        citations: list[str],
    ) -> Deployment:
        did = f"DEP-{next(self._dep_counter):03d}"
        deployment = Deployment(
            id=did,
            outcome_text=outcome_text,
            target=target,
            change_id=change_id,
            plan=plan,
            citations=citations,
            status="draft",
        )
        self.deployments[did] = deployment
        audit.log_event(
            "deployment_created",
            {"deployment_id": did, "target": target, "change_id": change_id},
        )
        return deployment

    def create_approval(self, deployment_id: str, summary: str) -> Approval:
        aid = f"APR-{next(self._appr_counter):03d}"
        approval = Approval(id=aid, deployment_id=deployment_id)
        self.approvals[aid] = approval
        deployment = self.deployments.get(deployment_id)
        if deployment is not None:
            deployment.approval_id = aid
            deployment.status = "pending_approval"
        audit.log_event(
            "approval_requested",
            {"approval_id": aid, "deployment_id": deployment_id, "summary": summary},
        )
        return approval

    def confirm_human(self, approval_id: str) -> Approval | None:
        approval = self.approvals.get(approval_id)
        if approval is None:
            return None
        approval.human_confirmed = True
        audit.log_event("approval_human_confirmed", {"approval_id": approval_id})
        self._maybe_approve(approval)
        return approval

    def webhook_confirmed(self, deployment_id: str) -> Approval | None:
        deployment = self.deployments.get(deployment_id)
        if deployment is None or deployment.approval_id is None:
            return None
        approval = self.approvals.get(deployment.approval_id)
        if approval is None:
            return None
        approval.webhook_confirmed = True
        audit.log_event(
            "approval_webhook_confirmed",
            {"approval_id": approval.id, "deployment_id": deployment_id},
        )
        self._maybe_approve(approval)
        return approval

    def reject(self, approval_id: str) -> Approval | None:
        approval = self.approvals.get(approval_id)
        if approval is None:
            return None
        approval.status = "rejected"
        deployment = self.deployments.get(approval.deployment_id)
        if deployment is not None:
            deployment.status = "rejected"
        audit.log_event("approval_rejected", {"approval_id": approval_id})
        return approval

    def _maybe_approve(self, approval: Approval) -> None:
        if not (approval.human_confirmed and approval.webhook_confirmed):
            return
        approval.status = "confirmed"
        deployment = self.deployments.get(approval.deployment_id)
        if deployment is not None and deployment.status == "pending_approval":
            deployment.status = "approved"
            audit.log_event(
                "deployment_approved",
                {"deployment_id": deployment.id, "approval_id": approval.id},
            )
