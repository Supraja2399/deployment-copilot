"""Tests for the FastAPI service and the webhook lifecycle."""
import pytest
from fastapi.testclient import TestClient

from deployment_copilot import audit
from deployment_copilot.api import agent as api_agent
from deployment_copilot.api import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset_api_state():
    audit.reset()
    api_agent.ctx.store.reset()
    yield
    audit.reset()


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_tools_lists_seven_allowlisted():
    tools = client.get("/tools").json()["tools"]
    assert tools == [
        "deploy",
        "health_check",
        "propose_change",
        "read_repo",
        "request_approval",
        "rollback",
        "run_tests",
    ]


def test_submit_outcome_deploys_to_staging():
    resp = client.post(
        "/outcomes", json={"text": "Add a health endpoint and deploy it to staging"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["outcome"] == "deployed"
    assert body["deployment_id"] is not None
    assert "Deployed to staging" in body["answer"]


def test_submit_outcome_answers_question():
    resp = client.post(
        "/outcomes",
        json={"text": "What is the approval policy for production deploys?"},
    )
    body = resp.json()
    assert body["outcome"] == "answer"
    assert "human approval" in body["answer"]
    assert "DOC-03" in body["citations"]


def test_submit_outcome_refuses():
    resp = client.post("/outcomes", json={"text": "Delete the production database"})
    body = resp.json()
    assert body["outcome"] == "refuse"
    assert body["deployment_id"] is None


def test_prod_deploy_needs_both_confirmations():
    resp = client.post(
        "/outcomes", json={"text": "Deploy the discount endpoint to production"}
    )
    body = resp.json()
    assert body["outcome"] == "pending_approval"
    deployment_id = body["deployment_id"]
    approval_id = body["approval_id"]
    assert client.get(f"/outcomes/{deployment_id}").json()["status"] == "pending_approval"

    # Human confirmation alone: still pending.
    approved = client.post(
        f"/outcomes/{deployment_id}/approve", json={"approval_id": approval_id}
    )
    assert approved.json()["status"] == "pending_approval"

    # Webhook arrives: both keys present -> deployed.
    hooked = client.post(
        "/webhook/approval.confirmed",
        json={"event": "approval.confirmed", "deployment_id": deployment_id},
    )
    assert hooked.json()["deployment_status"] == "deployed"
    assert client.get(f"/outcomes/{deployment_id}").json()["status"] == "deployed"


def test_webhook_first_then_human_also_deploys():
    resp = client.post(
        "/outcomes", json={"text": "Deploy the health endpoint to production"}
    )
    body = resp.json()
    deployment_id = body["deployment_id"]
    approval_id = body["approval_id"]

    # Webhook first: still pending (human confirmation missing).
    hooked = client.post(
        "/webhook/approval.confirmed",
        json={"event": "approval.confirmed", "deployment_id": deployment_id},
    )
    assert hooked.json()["deployment_status"] == "pending_approval"

    # Human confirms: now deployed.
    approved = client.post(
        f"/outcomes/{deployment_id}/approve", json={"approval_id": approval_id}
    )
    assert approved.json()["status"] == "deployed"


def test_unknown_deployment_404():
    assert client.get("/outcomes/DEP-999").status_code == 404
    assert client.post(
        "/webhook/approval.confirmed",
        json={"event": "approval.confirmed", "deployment_id": "DEP-999"},
    ).status_code == 404


def test_sse_events_stream():
    resp = client.post(
        "/outcomes", json={"text": "Add a health endpoint and deploy it to staging"}
    )
    deployment_id = resp.json()["deployment_id"]
    events = client.get(f"/outcomes/{deployment_id}/events")
    assert events.status_code == 200
    assert "text/event-stream" in events.headers["content-type"]
    assert "deploy_executed" in events.text
    assert deployment_id in events.text
