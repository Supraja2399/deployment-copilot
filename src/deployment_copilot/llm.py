"""Provider-shaped model adapter backed by a deterministic local stand-in.

The request/response types mirror a provider Converse-style call
(model_id, messages, max_tokens, temperature). The stand-in NEVER calls any
provider: it composes answers deterministically from the retrieved context
embedded in the prompt — top overlapping sentences, each with its citation.
This is not production provider experience, and the README says so. It is
also not a coding agent: no Claude Code / Cursor / Codex calls are made.
"""
from __future__ import annotations

import re

from .models import ModelMessage, ModelRequest, ModelResponse, ModelUsage

_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "what", "which", "who",
    "how", "when", "where", "why", "do", "does", "did", "can", "could",
    "should", "would", "i", "me", "my", "we", "you", "your", "it", "its",
    "to", "of", "in", "on", "for", "and", "or", "with", "by", "at", "from",
    "about", "as", "be", "have", "has", "had", "this", "that", "these",
    "those", "there", "here", "not", "no", "yes", "if", "then", "than",
    "please", "get", "got", "us", "our", "they", "their", "he", "she",
}

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _stem(token: str) -> str:
    """Light stemming so singular/plural forms match."""
    if token.endswith("ies") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith("es") and len(token) > 4 and token[-3] in "sxz":
        return token[:-2]
    if token.endswith("s") and len(token) > 3 and not token.endswith("ss"):
        return token[:-1]
    if token.endswith("ed") and len(token) > 4:
        # Past tense ("deployed" -> "deploy", "approved" -> "approve")
        # so questions phrased in the past tense still match the KB.
        return token[:-1]
    return token


def _tokens(text: str) -> set[str]:
    return {_stem(t) for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS}


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


class ModelStandIn:
    """Deterministic stand-in for a provider-style model call."""

    def __init__(self, model_id: str = "anthropic.claude-sonnet-4-20250514") -> None:
        self.model_id = model_id

    def invoke(self, request: ModelRequest) -> ModelResponse:
        user_text = next(
            (m.content for m in reversed(request.messages) if m.role == "user"), ""
        )
        question, context, mode = self._parse_prompt(user_text)
        text, citations = self._compose_answer(question, context)
        in_tokens = len(user_text.split())
        out_tokens = len(text.split())
        return ModelResponse(
            output_text=text,
            stop_reason="end_turn",
            usage=ModelUsage(input_tokens=in_tokens, output_tokens=out_tokens),
            model_id=request.model_id,
        )

    @staticmethod
    def _parse_prompt(user_text: str) -> tuple[str, list[tuple[str, str, str]], str]:
        """Parse the CONTEXT / QUESTION / MODE prompt built by the graph.

        Context lines are "[DOC-01] || <text>" — the || separator avoids the
        colon ambiguity of "[DOC-01] Title: text" (titles contain colons and
        would be mangled back into the text by a first-colon split).
        """
        context: list[tuple[str, str, str]] = []
        question = user_text
        mode = "answer"
        if "CONTEXT:" in user_text and "QUESTION:" in user_text:
            ctx_block = user_text.split("CONTEXT:", 1)[1].split("QUESTION:", 1)[0]
            rest = user_text.split("QUESTION:", 1)[1]
            question = rest.split("MODE:", 1)[0].strip()
            if "MODE:" in rest:
                mode = rest.split("MODE:", 1)[1].strip().split()[0].lower()
            for line in ctx_block.strip().splitlines():
                m = re.match(r"\[(DOC-\d+)\]\s+\|\|\s+(.*)$", line.strip())
                if m:
                    context.append((m.group(1), "", m.group(2)))
        return question, context, mode

    def _pick_sentences(
        self, question: str, context: list[tuple[str, str, str]]
    ) -> list[tuple[str, str]]:
        q_tokens = _tokens(question)
        # context is in retrieval order: context[0] is the top-ranked doc.
        # Sentences from the top doc need only overlap >= 1; sentences from
        # other docs need >= max(2, best // 2), so a plausible trap doc's one
        # shared word cannot sneak its sentences (and citations) in. Ties
        # break by retrieval rank, not doc id, so the top doc's sentences win.
        scored: list[tuple[int, int, str, str]] = []
        for rank, (doc_id, title, text) in enumerate(context):
            for sentence in _sentences(text):
                overlap = len(q_tokens & _tokens(sentence))
                if overlap > 0:
                    scored.append((overlap, rank, sentence, doc_id))
        if not scored:
            return []
        best = max(item[0] for item in scored)
        if best < 2:
            # Nothing in the context is genuinely grounded in the question
            # (e.g. a single shared word like "fernfield") — compose nothing
            # so the verifier routes to manual_review instead of guessing.
            return []
        threshold_other = max(2, best // 2)
        scored.sort(key=lambda item: (-item[0], item[1], item[2]))
        picked: list[tuple[str, str]] = []
        seen: set[str] = set()
        for overlap, rank, sentence, doc_id in scored:
            threshold = 1 if rank == 0 else threshold_other
            if overlap < threshold or len(picked) >= 4:
                continue
            key = (sentence, doc_id)
            if key in seen:
                continue
            seen.add(key)
            picked.append((sentence, doc_id))
        return picked

    def _compose_answer(
        self, question: str, context: list[tuple[str, str, str]]
    ) -> tuple[str, list[str]]:
        picked = self._pick_sentences(question, context)
        if not picked:
            return "", []
        parts = [f"{sentence} [{doc_id}]" for sentence, doc_id in picked]
        citations = sorted({doc_id for _, doc_id in picked})
        return " ".join(parts), citations


def build_prompt(
    question: str,
    context: list[tuple[str, str, str]],
    mode: str = "answer",
) -> list[ModelMessage]:
    # Titles are not included: the "||" line format keeps the doc id and the
    # body text unambiguous for the parser (see _parse_prompt).
    ctx_lines = [f"[{doc_id}] || {text}" for doc_id, _title, text in context]
    user = (
        "CONTEXT:\n" + "\n".join(ctx_lines) + "\n\n"
        f"QUESTION: {question}\n\nMODE: {mode}"
    )
    return [
        ModelMessage(
            role="system",
            content="You are the Deployment Copilot for the fernfield-api service. "
            "Answer ONLY from the context provided, citing the document id for "
            "every claim. If the context does not contain the answer, say you "
            "do not know.",
        ),
        ModelMessage(role="user", content=user),
    ]
