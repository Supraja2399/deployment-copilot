"""Reusable evaluation-framework module.

This is the practice artifact: a frozen-eval harness with rubric-style
scoring (safety / effectiveness / groundedness), per-split results,
citation-coverage accounting, and a CI-style deploy gate. The local rubric
scorer is in the same spirit as DeepEval/G-Eval — it is explicitly NOT a
DeepEval or G-Eval integration and makes no claim to be one.
"""
from .harness import EvalResult, run_eval
from .rubric import rubric_score

__all__ = ["EvalResult", "run_eval", "rubric_score"]
