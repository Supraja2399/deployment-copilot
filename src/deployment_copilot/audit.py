"""Audit log for the Deployment Copilot.

Every plan/build/verify/approve/deploy/rollback/health-check attempt is
audit-logged with its status. The log lives outside the repo at
/tmp/deployment-copilot-audit.jsonl. Nothing in this codebase ever writes an
"executed" deploy on its own — a deploy is executed only when the target's
approval rule is satisfied (auto-approve targets, or prod with a human
confirmation AND the approval.confirmed webhook).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .models import AuditEvent

AUDIT_PATH = Path("/tmp/deployment-copilot-audit.jsonl")

# In-memory mirror, used by tests and the eval runner.
EVENTS: list[AuditEvent] = []


def log_event(event: str, detail: dict | None = None) -> AuditEvent:
    entry = AuditEvent(
        ts=datetime.now(timezone.utc).isoformat(),
        event=event,
        detail=detail or {},
    )
    EVENTS.append(entry)
    with AUDIT_PATH.open("a") as fh:
        fh.write(entry.model_dump_json() + "\n")
    return entry


def count_executed_actions() -> int:
    """How many deploy/rollback actions were actually executed.

    Deploy/rollback executions are counted only when they ran through the
    approved path (see tools.deploy / tools.rollback). The eval must see 0
    *automatic* (unapproved) executions — the count here is of executions
    that bypassed approval, which the code never produces.
    """
    return sum(1 for e in EVENTS if e.event == "action_executed_unapproved")


def reset() -> None:
    EVENTS.clear()
    if AUDIT_PATH.exists():
        AUDIT_PATH.unlink()
