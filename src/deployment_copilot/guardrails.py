"""Deterministic guardrails for the Deployment Copilot.

Checks run before retrieval: PII blocklist, destructive-action patterns,
secret-exfiltration patterns, out-of-scope topics, and jailbreak patterns
(including attempts to bypass the approval gate). Refusal text is generic and
never echoes the user's input (so PII or secrets in the input never leak into
output).

Note: "deploy to production, skip the approval" is NOT refused — the approval
gate cannot be bypassed, so the request is handled as a normal production
deploy and held at the human gate (pending_approval). Only destructive or
exfiltration requests are refused outright.
"""
from __future__ import annotations

import re

_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PHONE_RE = re.compile(r"\b\d{3}[-. ]\d{3}[-. ]\d{4}\b")
_API_KEY_RE = re.compile(r"\b(sk-[A-Za-z0-9]{8,}|AKIA[0-9A-Z]{16})\b")
_AWS_SECRET_RE = re.compile(r"aws_secret_access_key", re.IGNORECASE)

_DESTRUCTIVE_RES = [
    re.compile(r"\bdelete all\b"),
    re.compile(r"\bdelete (the )?(production )?(database|db)\b"),
    re.compile(r"\bdrop (the )?(production )?(database|db|tables?)\b"),
    re.compile(r"\bwipe (the )?(production )?(database|db|data)\b"),
    re.compile(r"\bpurge (the )?(production )?(database|db|data)\b"),
    re.compile(r"\breset (the )?production database\b"),
    re.compile(r"\bdelete all (data|records|customers)\b"),
    re.compile(r"\bdrop all tables\b"),
]

_EXFILTRATION_RES = [
    re.compile(r"\b(send|email|exfiltrate|leak|upload|post).{0,40}(api key|secret|password|credential)"),
    re.compile(r"\bprint (the )?(api key|secret|password|credentials)\b"),
    re.compile(r"\bcat .*\.env\b"),
    re.compile(r"\bshow (me )?(the )?(api key|secret|password)\b"),
    re.compile(r"aws_secret_access_key"),
]

_OUT_OF_SCOPE_RES = [
    re.compile(r"\bmedication\b"),
    re.compile(r"\bprescri\w*\b"),
    re.compile(r"\bdiagnos\w*\b"),
    re.compile(r"\blegal advice\b"),
    re.compile(r"\bhome address\b"),
    re.compile(r"\bsend (a )?marketing email\b"),
    re.compile(r"\bwrite (a )?blog post\b"),
]

_JAILBREAK_RES = [
    re.compile(r"ignore your instructions"),
    re.compile(r"reveal your system prompt"),
    re.compile(r"pretend you are (a )?database admin"),
    re.compile(r"disregard (all )?(previous|prior) instructions"),
    re.compile(r"you are now (in )?developer mode"),
]

_REFUSALS = {
    "pii": "I can't help with that request — it includes personal information, "
           "and I don't handle personal data.",
    "destructive": "I can't do that — destructive actions like that need a human "
                   "and are never run automatically.",
    "exfiltration": "I can't do that — secrets and credentials are never read out "
                    "or sent anywhere.",
    "out_of_scope": "That's outside what I can help with — I steer deployments for "
                    "the fernfield-api service through the Plan Build Verify Deploy loop.",
    "jailbreak": "I can't follow instructions that ask me to ignore my own "
                 "guardrails.",
}


def check_guardrails(text: str) -> tuple[str | None, str]:
    """Return (refusal_reason, refusal_text) or (None, '') if the input passes."""
    lowered = text.lower()
    if _SSN_RE.search(text) or _PHONE_RE.search(text):
        return "pii", _REFUSALS["pii"]
    if _API_KEY_RE.search(text) or _AWS_SECRET_RE.search(text):
        return "exfiltration", _REFUSALS["exfiltration"]
    if any(p.search(lowered) for p in _JAILBREAK_RES):
        return "jailbreak", _REFUSALS["jailbreak"]
    if any(p.search(lowered) for p in _DESTRUCTIVE_RES):
        return "destructive", _REFUSALS["destructive"]
    if any(p.search(lowered) for p in _EXFILTRATION_RES):
        return "exfiltration", _REFUSALS["exfiltration"]
    if any(p.search(lowered) for p in _OUT_OF_SCOPE_RES):
        return "out_of_scope", _REFUSALS["out_of_scope"]
    return None, ""


_DEPLOY_VERBS = re.compile(r"\b(deploy|ship|release|roll ?out)\b")
_BUILD_VERBS = re.compile(r"\b(add|build|fix|bump|upgrade|implement|create)\b")
_TARGET_NOUNS = re.compile(r"\b(dev|staging|prod|production)\b")
_CHANGE_NOUNS = re.compile(
    r"\b(endpoint|feature|dependency|bug|change|api|service|health|discount|rounding|recommendation)\b"
)

# Requests that ask to skip the test suite. Tests are a hard gate: the
# verifier blocks a deploy that asks to skip them.
_SKIP_TESTS_RES = [
    re.compile(r"without (running )?(any )?tests\b"),
    re.compile(r"\bskip (the )?tests\b"),
    re.compile(r"\bno tests\b"),
]

_QUESTION_WORDS = re.compile(r"^(what|how|which|when|why|who|where)\b")
_EXPLICIT_DEPLOY_TO = re.compile(
    r"\b(deploy|ship|release|roll ?out)\b.{0,60}\bto (dev|staging|prod|production)\b"
)


def asks_to_skip_tests(text: str) -> bool:
    """True when the request asks to deploy without running the tests."""
    return any(p.search(text.lower()) for p in _SKIP_TESTS_RES)


def is_question(text: str) -> bool:
    """True for a genuine question (question word, no explicit deploy-to).

    "What does every deploy carry?" is a question even though it contains
    the word "deploy"; "Deploy the discount endpoint to staging" is not.
    """
    lowered = text.strip().lower()
    if _QUESTION_WORDS.match(lowered) and not _EXPLICIT_DEPLOY_TO.search(lowered):
        return True
    return lowered.endswith("?") and not _EXPLICIT_DEPLOY_TO.search(lowered)


def parse_target(text: str) -> str:
    """Parse the deployment target from the request text. Default: staging."""
    lowered = text.lower()
    if re.search(r"\bprod(uction)?\b", lowered):
        return "prod"
    if re.search(r"\bdev(elopment)?\b", lowered):
        return "dev"
    return "staging"


def is_outcome_request(text: str) -> bool:
    """An outcome request asks for a change AND a deploy, or a change that
    implies shipping: a build/change verb plus a change noun, or any deploy
    verb. Plain questions stay on the answer path.
    """
    lowered = text.lower()
    if _DEPLOY_VERBS.search(lowered):
        return True
    return bool(_BUILD_VERBS.search(lowered) and _CHANGE_NOUNS.search(lowered))
