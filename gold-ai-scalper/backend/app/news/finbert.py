"""Optional local FinBERT scorer (auxiliary feature only).

Requires ``pip install -r requirements-nlp.txt`` (transformers + torch, CPU is
fine) and ``ENABLE_FINBERT=true``. The default model is ``ProsusAI/finbert``;
its Hugging Face card does not state an explicit licence — review it (or
choose another model via ``FINBERT_MODEL``) before any commercial use.

FinBERT measures *generic* financial tone (positive/negative/neutral for the
companies/markets discussed). It does not know that a strong jobs report is
usually negative for gold, so its output is stored as a feature and never
overrides the gold rule engine.
"""
from __future__ import annotations

import logging
import os

log = logging.getLogger("gold.news")


def load_finbert():
    model = os.environ.get("FINBERT_MODEL", "ProsusAI/finbert")
    try:
        from transformers import pipeline  # type: ignore
    except ImportError:
        log.warning("FinBERT requested but transformers is not installed (requirements-nlp.txt)")
        return None
    try:
        clf = pipeline("text-classification", model=model, top_k=None, truncation=True)
    except Exception as e:  # model download / load failure
        log.warning("FinBERT load failed: %s", e)
        return None

    def score(text: str) -> dict:
        res = clf(text[:512])[0]
        return {r["label"].lower(): round(float(r["score"]), 4) for r in res}

    return score
