"""Offline TF-IDF retrieval over the local Fern & Field KB.

This is a deterministic, local TF-IDF index over a JSON store. It is NOT
vector search and NOT RAG in the embedding sense — the retrieval here is
deliberately a plain local search, labelled as such.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

from .models import Change, KBDoc, Repo, RetrievedDoc, Target

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _stem(token: str) -> str:
    """Light stemming so singular/plural forms match ("discount"/"discounts")."""
    if token.endswith("ies") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith("es") and len(token) > 4 and token[-3] in "sxz":
        return token[:-2]
    if token.endswith("s") and len(token) > 3 and not token.endswith("ss"):
        return token[:-1]
    if token.endswith("ed") and len(token) > 4:
        # Past tense ("escalated" -> "escalate", "approved" -> "approve")
        # so questions phrased in the past tense still match the KB.
        return token[:-1]
    return token


def tokenize(text: str) -> list[str]:
    return [_stem(t) for t in _TOKEN_RE.findall(text.lower())]


class TfIdfIndex:
    def __init__(self, docs: list[KBDoc]) -> None:
        self.docs = docs
        self._doc_tokens: list[list[str]] = []
        self._idf: dict[str, float] = {}
        n = len(docs)
        df: dict[str, int] = {}
        for doc in docs:
            tokens = tokenize(f"{doc.title} {doc.text}")
            self._doc_tokens.append(tokens)
            for tok in set(tokens):
                df[tok] = df.get(tok, 0) + 1
        for tok, count in df.items():
            self._idf[tok] = math.log((n + 1) / (count + 0.5)) + 1.0

    def _vector(self, tokens: list[str]) -> dict[str, float]:
        vec: dict[str, float] = {}
        for tok in tokens:
            vec[tok] = vec.get(tok, 0.0) + 1.0
        for tok in list(vec):
            vec[tok] = vec[tok] * self._idf.get(tok, 1.0)
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {tok: v / norm for tok, v in vec.items()}

    def search(self, query: str, top_k: int = 3) -> list[RetrievedDoc]:
        query_vec = self._vector(tokenize(query))
        scored: list[tuple[float, KBDoc]] = []
        for doc, tokens in zip(self.docs, self._doc_tokens):
            doc_vec = self._vector(tokens)
            score = sum(query_vec.get(t, 0.0) * doc_vec.get(t, 0.0) for t in query_vec)
            scored.append((score, doc))
        scored.sort(key=lambda pair: (-pair[0], pair[1].id))
        return [
            RetrievedDoc(doc_id=doc.id, title=doc.title, score=round(score, 4), text=doc.text)
            for score, doc in scored[:top_k]
        ]


def load_kb(data_dir: Path | None = None) -> list[KBDoc]:
    path = (data_dir or Path(__file__).resolve().parents[2] / "data" / "synthetic") / "kb.json"
    raw = json.loads(path.read_text())
    return [KBDoc(**item) for item in raw]


def load_repo(data_dir: Path | None = None) -> Repo:
    path = (data_dir or Path(__file__).resolve().parents[2] / "data" / "synthetic") / "repo.json"
    return Repo(**json.loads(path.read_text()))


def load_targets(data_dir: Path | None = None) -> dict[str, Target]:
    path = (
        data_dir or Path(__file__).resolve().parents[2] / "data" / "synthetic"
    ) / "targets.json"
    raw = json.loads(path.read_text())
    return {item["name"]: Target(**item) for item in raw}


def load_changes(data_dir: Path | None = None) -> list[Change]:
    path = (
        data_dir or Path(__file__).resolve().parents[2] / "data" / "synthetic"
    ) / "changes.json"
    raw = json.loads(path.read_text())
    return [Change(**item) for item in raw]
