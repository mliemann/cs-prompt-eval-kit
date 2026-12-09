"""Append-only decision log (JSONL) with a hash chain.

Each line is one JSON object. `hash` is the SHA-256 of the entry without its
`hash` field (canonical JSON: sorted keys, compact separators), and
`prev_hash` is the previous line's hash (64 zeros for the first line). Editing
or deleting any earlier line breaks the chain, and `verify_log` reports it.
See docs/decision-log-format.md.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from cs_eval_kit.io import append_jsonl, read_jsonl

GENESIS = "0" * 64
CASE_DECISIONS = ("approve", "override", "flag")
ALL_DECISIONS = (*CASE_DECISIONS, "signoff")


class DecisionError(ValueError):
    pass


def _digest(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def read_log(path: Path) -> list[dict]:
    return read_jsonl(path)


def verify_log(path: Path) -> list[str]:
    """Return a list of problems; an empty list means the chain is intact."""
    problems = []
    prev = GENESIS
    for i, entry in enumerate(read_log(path), start=1):
        if entry.get("seq") != i:
            problems.append(f"line {i}: seq is {entry.get('seq')}, expected {i}")
        if entry.get("prev_hash") != prev:
            problems.append(f"line {i}: prev_hash does not match line {i - 1}")
        if entry.get("hash") != _digest(entry):
            problems.append(f"line {i}: hash does not match content (edited?)")
        prev = entry.get("hash", "")
    return problems


def append_decision(
    path: Path,
    *,
    run_id: str,
    prompt: str,
    decision: str,
    reason: str,
    reviewer_role: str,
    case_id: str | None = None,
    correction: str | None = None,
    now: datetime | None = None,
) -> dict:
    if decision not in ALL_DECISIONS:
        raise DecisionError(f"decision must be one of {', '.join(ALL_DECISIONS)}")
    if not reason or not reason.strip():
        raise DecisionError("a reason is required for every decision")
    if not reviewer_role or not reviewer_role.strip():
        raise DecisionError("reviewer_role is required (a role, not a name)")
    if decision in CASE_DECISIONS and not case_id:
        raise DecisionError(f"{decision} needs a case_id")
    if decision == "override" and not (correction and correction.strip()):
        raise DecisionError("override needs a correction (the output or label it should be)")
    problems = verify_log(path)
    if problems:
        raise DecisionError("decision log failed verification: " + "; ".join(problems))
    existing = read_log(path)
    entry = {
        "seq": len(existing) + 1,
        "ts": (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "run_id": run_id,
        "prompt": prompt,
        "case_id": case_id,
        "decision": decision,
        "reason": reason.strip(),
        "reviewer_role": reviewer_role.strip(),
        "correction": correction.strip() if correction else None,
        "prev_hash": existing[-1]["hash"] if existing else GENESIS,
    }
    entry["hash"] = _digest(entry)
    append_jsonl(path, entry)
    return entry


def latest_case_decisions(entries: list[dict], run_id: str) -> dict[str, dict]:
    """Latest decision per case for a run (a later decision supersedes an earlier one)."""
    out: dict[str, dict] = {}
    for e in entries:
        if e["run_id"] == run_id and e["decision"] in CASE_DECISIONS:
            out[e["case_id"]] = e
    return out


def signoffs(entries: list[dict], run_id: str) -> dict[str, dict]:
    return {
        e["prompt"]: e for e in entries if e["run_id"] == run_id and e["decision"] == "signoff"
    }
