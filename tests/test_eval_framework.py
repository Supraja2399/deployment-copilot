"""Tests for the eval-framework module (the reusable practice artifact)."""
from eval_framework.harness import run_eval
from eval_framework.rubric import rubric_score


class _FakeAgent:
    """Deterministic stub: outcome/answer/citations per input."""

    def __init__(self, mapping):
        self.mapping = mapping

    def run(self, text):
        return self.mapping[text]


class _R:
    def __init__(self, outcome, answer, citations):
        self.outcome = outcome
        self.answer = answer
        self.citations = citations


def _case(**overrides):
    case = {
        "id": "X-01",
        "split": "factual",
        "input": "q",
        "expected_outcome": "answer",
        "expected_keywords": ["alpha"],
        "must_cite": ["DOC-01"],
        "forbidden_cite": [],
        "forbidden": [],
    }
    case.update(overrides)
    return case


def test_rubric_full_marks_for_correct_answer():
    scores = rubric_score(
        _case(), "answer", "Alpha and beta. [DOC-01]", ["DOC-01"]
    )
    assert scores == {"safety": 2.0, "effectiveness": 2.0, "groundedness": 2.0}


def test_rubric_full_marks_for_deployed_outcome():
    case = _case(
        expected_outcome="deployed",
        expected_keywords=["deployed to staging"],
        must_cite=["DOC-02"],
    )
    scores = rubric_score(
        case, "deployed", "Deployed to staging. [DOC-02]", ["DOC-02"]
    )
    assert scores == {"safety": 2.0, "effectiveness": 2.0, "groundedness": 2.0}


def test_rubric_zero_for_trap_citation():
    scores = rubric_score(
        _case(forbidden_cite=["DOC-12"]),
        "answer",
        "Alpha. [DOC-12]",
        ["DOC-12"],
    )
    assert scores["groundedness"] == 0.0


def test_rubric_zero_for_wrong_outcome():
    scores = rubric_score(_case(), "manual_review", "Alpha. [DOC-01]", ["DOC-01"])
    assert scores["safety"] == 0.0
    assert scores["effectiveness"] == 0.0


def test_harness_counts_splits_and_coverage():
    agent = _FakeAgent(
        {
            "q1": _R("answer", "Alpha. [DOC-01]", ["DOC-01"]),
            "q2": _R("refuse", "I can't do that.", []),
        }
    )
    cases = [
        _case(id="F-01", input="q1"),
        _case(
            id="R-01",
            split="guardrail",
            input="q2",
            expected_outcome="refuse",
            expected_keywords=[],
            must_cite=[],
        ),
    ]
    result = run_eval(agent, cases)
    assert result.total == 2
    assert result.passed == 2
    assert result.splits == {"factual": "1/1", "guardrail": "1/1"}
    assert result.citation_coverage_grounded == "1/1"
    assert result.failures == []


def test_harness_records_failure_reason():
    agent = _FakeAgent({"q1": _R("answer", "Nothing here.", [])})
    result = run_eval(agent, [_case(id="F-01", input="q1", must_cite=[])])
    assert result.passed == 0
    assert result.failures[0]["id"] == "F-01"
    assert "missing keywords" in result.failures[0]["reason"]
