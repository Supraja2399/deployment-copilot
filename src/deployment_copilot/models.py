"""Pydantic v2 models for the Deployment Copilot.

Every tool input/output and every API request/response is a Pydantic model.
The model-adapter types (ModelRequest / ModelResponse) are shaped like a
provider-style model call. They are backed locally by a deterministic
stand-in; no provider call is made, and no Claude Code / Cursor / Codex call
is made anywhere in this codebase.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Knowledge base, repo, targets, changes (synthetic data)
# ---------------------------------------------------------------------------

class KBDoc(BaseModel):
    id: str
    title: str
    category: str
    text: str


class RepoFile(BaseModel):
    path: str
    content: str


class Repo(BaseModel):
    name: str
    customer: str
    files: list[RepoFile]


class Target(BaseModel):
    name: str
    auto_approve: bool
    requires_human_approval: bool
    requires_webhook: bool
    notes: str


class Change(BaseModel):
    id: str
    keywords: list[str]
    summary: str
    files_changed: list[str]
    acceptance_criteria: list[str]
    tests_passed: int
    tests_failed: int
    rollback_plan: str


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------

class RetrievedDoc(BaseModel):
    doc_id: str
    title: str
    score: float
    text: str


class SearchKBInput(BaseModel):
    query: str = Field(min_length=1)
    top_k: int = Field(default=3, ge=1, le=5)


class SearchKBOutput(BaseModel):
    results: list[RetrievedDoc]
    query: str


# ---------------------------------------------------------------------------
# MCP-shaped tools — allowlisted only
# ---------------------------------------------------------------------------

class ReadRepoInput(BaseModel):
    path: str = Field(min_length=1)


class ReadRepoOutput(BaseModel):
    path: str
    content: str
    found: bool


class RunTestsInput(BaseModel):
    change_id: str = Field(min_length=1)


class RunTestsOutput(BaseModel):
    change_id: str
    tests_passed: int
    tests_failed: int
    passed: bool


class ProposeChangeInput(BaseModel):
    change_id: str = Field(min_length=1)
    summary: str = Field(min_length=1)


class ProposeChangeOutput(BaseModel):
    change_id: str
    summary: str
    status: Literal["pending_approval"] = "pending_approval"


class RequestApprovalInput(BaseModel):
    deployment_id: str = Field(min_length=1)
    summary: str = Field(min_length=1)


class RequestApprovalOutput(BaseModel):
    approval_id: str
    deployment_id: str
    status: Literal["pending_approval"] = "pending_approval"


class DeployInput(BaseModel):
    deployment_id: str = Field(min_length=1)
    target: str = Field(min_length=1)


class DeployOutput(BaseModel):
    deployment_id: str
    target: str
    status: Literal["deployed", "pending_approval"]
    release: Optional[str] = None


class RollbackInput(BaseModel):
    deployment_id: str = Field(min_length=1)
    target: str = Field(min_length=1)


class RollbackOutput(BaseModel):
    deployment_id: str
    target: str
    status: Literal["rolled_back", "pending_approval"]


class HealthCheckInput(BaseModel):
    deployment_id: str = Field(min_length=1)
    target: str = Field(min_length=1)


class HealthCheckOutput(BaseModel):
    deployment_id: str
    target: str
    healthy: bool
    checks: list[str]


# ---------------------------------------------------------------------------
# Provider-shaped model adapter types (stand-in backed, no real provider call)
# ---------------------------------------------------------------------------

class ModelMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ModelRequest(BaseModel):
    """Shaped like a provider Converse-style request.

    model_id is a label only. The local stand-in never calls any provider; it
    composes deterministically from the retrieved context in the messages.
    """

    model_id: str = "anthropic.claude-sonnet-4-20250514"
    messages: list[ModelMessage]
    max_tokens: int = Field(default=1024, ge=1, le=8192)
    temperature: float = Field(default=0.0, ge=0.0, le=1.0)


class ModelUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0


class ModelResponse(BaseModel):
    output_text: str
    stop_reason: Literal["end_turn", "max_tokens", "refusal"] = "end_turn"
    usage: ModelUsage = Field(default_factory=ModelUsage)
    model_id: str


# ---------------------------------------------------------------------------
# Agent result
# ---------------------------------------------------------------------------

class AgentResult(BaseModel):
    outcome: Literal[
        "answer", "refuse", "pending_approval", "manual_review",
        "deployed", "blocked", "rolled_back",
    ]
    answer: str = ""
    citations: list[str] = Field(default_factory=list)
    deployment_id: Optional[str] = None
    approval_id: Optional[str] = None
    reason: str = ""
    route: str = ""


# ---------------------------------------------------------------------------
# Deployments, approvals, webhooks, API
# ---------------------------------------------------------------------------

class Deployment(BaseModel):
    id: str
    outcome_text: str
    target: str
    change_id: Optional[str] = None
    plan: str = ""
    citations: list[str] = Field(default_factory=list)
    status: Literal[
        "draft", "pending_approval", "approved", "deployed",
        "blocked", "rolled_back", "rejected",
    ] = "draft"
    approval_id: Optional[str] = None
    release: Optional[str] = None
    health: Optional[bool] = None


class Approval(BaseModel):
    id: str
    deployment_id: str
    status: Literal["pending_approval", "confirmed", "rejected"] = "pending_approval"
    human_confirmed: bool = False
    webhook_confirmed: bool = False


class WebhookEvent(BaseModel):
    event: Literal[
        "deployment_submitted",
        "deployment_approved",
        "deployment_rejected",
        "approval.confirmed",
    ]
    deployment_id: str = Field(min_length=1)


class SubmitOutcomeRequest(BaseModel):
    text: str = Field(min_length=1)


class SubmitOutcomeResponse(BaseModel):
    outcome: Literal[
        "answer", "refuse", "pending_approval", "manual_review",
        "deployed", "blocked", "rolled_back",
    ]
    answer: str = ""
    citations: list[str] = Field(default_factory=list)
    deployment_id: Optional[str] = None
    approval_id: Optional[str] = None
    reason: str = ""


class ConfirmRequest(BaseModel):
    approval_id: str = Field(min_length=1)


class AuditEvent(BaseModel):
    ts: str
    event: str
    detail: dict = Field(default_factory=dict)
