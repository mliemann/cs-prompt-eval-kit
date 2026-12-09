"""Scorers: classification metrics and a rubric for free-text replies."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence

DEFAULT_BLAME = ["your fault", "you should have", "user error"]
_SHOUT_RE = re.compile(r"\b[A-Z]{4,}\b")


def accuracy(y_true: Sequence, y_pred: Sequence) -> float:
    if not y_true:
        return 0.0
    return sum(t == p for t, p in zip(y_true, y_pred, strict=True)) / len(y_true)


def precision_recall_f1(y_true: Sequence[bool], y_pred: Sequence[bool]) -> tuple[float, ...]:
    tp = sum(t and p for t, p in zip(y_true, y_pred, strict=True))
    fp = sum((not t) and p for t, p in zip(y_true, y_pred, strict=True))
    fn = sum(t and (not p) for t, p in zip(y_true, y_pred, strict=True))
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return precision, recall, f1


def macro_f1(y_true: Sequence[str], y_pred: Sequence[str], labels: Sequence[str]) -> float:
    """Unweighted mean of per-label F1 over `labels` present in y_true."""
    present = [lab for lab in labels if lab in y_true]
    if not present:
        return 0.0
    scores = []
    for lab in present:
        _, _, f1 = precision_recall_f1([t == lab for t in y_true], [p == lab for p in y_pred])
        scores.append(f1)
    return sum(scores) / len(scores)


def percentile(values: Sequence[float], pct: float) -> float:
    """Nearest-rank percentile; 0.0 for an empty list."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return float(ordered[rank - 1])


def fact_coverage(text: str, facts: Sequence[str]) -> float:
    if not facts:
        return 1.0
    lower = text.lower()
    return sum(f.lower() in lower for f in facts) / len(facts)


def word_count(text: str) -> int:
    return len(text.split())


def rubric(text: str, facts: Sequence[str], header: dict) -> dict[str, bool]:
    """Checks for a free-text output. Every value True means the case passes the rubric."""
    lower = text.lower()
    forbidden = [p.lower() for p in header.get("forbidden_phrases", [])]
    checks = {
        "facts_present": fact_coverage(text, facts) == 1.0,
        "no_forbidden_phrases": not any(p in lower for p in forbidden),
        "within_length": 0 < word_count(text) <= int(header.get("max_words", 150)),
        "tone_ok": not _SHOUT_RE.search(text)
        and "!!" not in text
        and not any(b in lower for b in DEFAULT_BLAME),
    }
    sections = header.get("required_sections")
    if sections:
        checks["sections_present"] = all(s.lower() in lower for s in sections)
    return checks
