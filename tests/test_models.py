"""Tests for Pydantic schemas and the provider-shaped model adapter."""
import pytest
from pydantic import ValidationError

from deployment_copilot.llm import ModelStandIn, build_prompt
from deployment_copilot.models import (
    DeployInput,
    ModelRequest,
    ProposeChangeInput,
    ReadRepoInput,
    SearchKBInput,
    SubmitOutcomeRequest,
    WebhookEvent,
)


def test_search_kb_input_validation():
    assert SearchKBInput(query="approval", top_k=3).top_k == 3
    with pytest.raises(ValidationError):
        SearchKBInput(query="approval", top_k=0)
    with pytest.raises(ValidationError):
        SearchKBInput(query="")


def test_tool_inputs_validate():
    assert ReadRepoInput(path="app.py").path == "app.py"
    with pytest.raises(ValidationError):
        ReadRepoInput(path="")
    assert DeployInput(deployment_id="DEP-001", target="prod").target == "prod"
    with pytest.raises(ValidationError):
        ProposeChangeInput(change_id="CHG-01", summary="")


def test_webhook_event_enum():
    event = WebhookEvent(event="approval.confirmed", deployment_id="DEP-001")
    assert event.event == "approval.confirmed"
    with pytest.raises(ValidationError):
        WebhookEvent(event="unknown", deployment_id="DEP-001")


def test_submit_outcome_request():
    req = SubmitOutcomeRequest(text="Deploy the health endpoint to staging")
    assert req.text.startswith("Deploy")
    with pytest.raises(ValidationError):
        SubmitOutcomeRequest(text="")


def test_model_standin_answers_only_from_context():
    standin = ModelStandIn()
    context = [
        ("DOC-03", "", "Production deploys require human approval. Dev deploys auto-approve."),
    ]
    messages = build_prompt(
        "What is the approval policy for production deploys?", context
    )
    response = standin.invoke(ModelRequest(messages=messages))
    assert "human approval" in response.output_text
    assert "[DOC-03]" in response.output_text
    assert response.model_id == "anthropic.claude-sonnet-4-20250514"


def test_model_standin_empty_without_grounding():
    standin = ModelStandIn()
    context = [("DOC-03", "", "Production deploys require human approval.")]
    messages = build_prompt("What is the airspeed of a swallow?", context)
    response = standin.invoke(ModelRequest(messages=messages))
    assert response.output_text == ""
