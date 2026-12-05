"""FastAPI service for the Deployment Copilot.

Endpoints:
  POST /outcomes                      submit an outcome (retries x3, then manual_review)
  GET  /outcomes/{id}                 deployment status
  GET  /outcomes/{id}/events         SSE stream of audit events for the deployment
  POST /outcomes/{id}/approve        human confirms an approval
  POST /webhook/approval.confirmed   approval.confirmed webhook event
  GET  /tools                         the 7 allowlisted tools
  GET  /health                        liveness

A production deployment executes only after BOTH the human confirmation
(POST /outcomes/{id}/approve) AND the approval.confirmed webhook arrive.
Either one alone leaves it PENDING_APPROVAL.
"""
from __future__ import annotations

import json

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse

from . import audit
from .graph import build_agent
from .models import (
    ConfirmRequest,
    SubmitOutcomeRequest,
    SubmitOutcomeResponse,
    WebhookEvent,
)
from .tools import ALLOWED_TOOLS, finalize_deployment

app = FastAPI(title="Deployment Copilot (simulation)")
agent = build_agent()

MAX_TRIES = 3


@app.post("/outcomes", response_model=SubmitOutcomeResponse)
def submit_outcome(req: SubmitOutcomeRequest) -> SubmitOutcomeResponse:
    last_error: Exception | None = None
    for _ in range(MAX_TRIES):
        try:
            result = agent.run(req.text)
            return SubmitOutcomeResponse(
                outcome=result.outcome,
                answer=result.answer,
                citations=result.citations,
                deployment_id=result.deployment_id,
                approval_id=result.approval_id,
                reason=result.reason,
            )
        except Exception as exc:  # transient failure -> retry, never guess
            last_error = exc
    audit.log_event("outcome_manual_review_after_retries", {"error": str(last_error)})
    return SubmitOutcomeResponse(
        outcome="manual_review",
        answer="The copilot could not complete this request — routing to a human.",
        reason="retries_exhausted",
    )


@app.get("/outcomes/{deployment_id}")
def get_outcome(deployment_id: str):
    deployment = agent.ctx.store.deployments.get(deployment_id)
    if deployment is None:
        raise HTTPException(status_code=404, detail="deployment not found")
    return deployment.model_dump()


@app.get("/outcomes/{deployment_id}/events")
def outcome_events(deployment_id: str):
    deployment = agent.ctx.store.deployments.get(deployment_id)
    if deployment is None:
        raise HTTPException(status_code=404, detail="deployment not found")

    def generate():
        for event in audit.EVENTS:
            if event.detail.get("deployment_id") == deployment_id:
                yield f"data: {event.model_dump_json()}\n\n"
        yield "data: {\"event\": \"stream_end\"}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.post("/outcomes/{deployment_id}/approve")
def approve(deployment_id: str, req: ConfirmRequest):
    deployment = agent.ctx.store.deployments.get(deployment_id)
    if deployment is None:
        raise HTTPException(status_code=404, detail="deployment not found")
    approval = agent.ctx.store.confirm_human(req.approval_id)
    if approval is None:
        raise HTTPException(status_code=404, detail="approval not found")
    if approval.status == "confirmed" and deployment.status == "approved":
        finalize_deployment(agent.ctx, deployment_id)
    return {
        "deployment_id": deployment_id,
        "approval_id": approval.id,
        "status": deployment.status,
        "human_confirmed": approval.human_confirmed,
        "webhook_confirmed": approval.webhook_confirmed,
    }


@app.post("/webhook/approval.confirmed")
def webhook_approval_confirmed(event: WebhookEvent):
    if event.event != "approval.confirmed":
        raise HTTPException(status_code=400, detail="unknown event")
    store = agent.ctx.store
    approval = store.webhook_confirmed(event.deployment_id)
    if approval is None:
        raise HTTPException(status_code=404, detail="deployment not found")
    deployment = store.deployments[event.deployment_id]
    if approval.status == "confirmed" and deployment.status == "approved":
        finalize_deployment(agent.ctx, event.deployment_id)
    return {
        "event": event.event,
        "deployment_id": event.deployment_id,
        "deployment_status": deployment.status,
        "approval_status": approval.status,
    }


@app.get("/tools")
def list_tools():
    return {"tools": sorted(ALLOWED_TOOLS)}


@app.get("/health")
def health():
    return {"status": "ok"}
