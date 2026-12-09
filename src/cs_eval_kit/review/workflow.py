"""Reviewer actions: decide on a queued case, sign off a prompt version, interactive review."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from cs_eval_kit.io import read_json, read_jsonl
from cs_eval_kit.review.gate import review_state
from cs_eval_kit.review.log import DecisionError, append_decision, read_log


def _load(run_dir: Path) -> tuple[dict, list[dict]]:
    return read_json(run_dir / "results.json"), read_jsonl(run_dir / "review_queue.jsonl")


def decide(run_dir: Path, log_path: Path, case_id: str, decision: str, reason: str,
           reviewer_role: str, correction: str | None = None) -> dict:
    results, queue = _load(run_dir)
    item = next((q for q in queue if q["case_id"] == case_id), None)
    if item is None:
        raise DecisionError(f"{case_id} is not in the review queue for {results['run_id']}")
    if decision == "signoff":
        raise DecisionError("use signoff for a prompt version, not a case")
    return append_decision(
        log_path,
        run_id=results["run_id"],
        prompt=item["prompt"],
        case_id=case_id,
        decision=decision,
        reason=reason,
        reviewer_role=reviewer_role,
        correction=correction,
    )


def signoff(run_dir: Path, log_path: Path, prompt: str, reason: str, reviewer_role: str) -> dict:
    results, queue = _load(run_dir)
    entry = next((p for p in results["prompts"] if p["key"] == prompt), None)
    if entry is None:
        raise DecisionError(f"{prompt} is not part of {results['run_id']}")
    if not entry["automated_pass"]:
        raise DecisionError(
            f"{prompt} missed its automated thresholds; fix the prompt and re-run instead"
        )
    state = review_state(queue, read_log(log_path), results["run_id"], prompt)
    if state["pending"]:
        raise DecisionError(f"{len(state['pending'])} case(s) still pending review")
    if state["flagged"]:
        raise DecisionError(f"{len(state['flagged'])} case(s) are flagged; resolve them first")
    return append_decision(
        log_path,
        run_id=results["run_id"],
        prompt=prompt,
        decision="signoff",
        reason=reason,
        reviewer_role=reviewer_role,
    )


def pending_items(run_dir: Path, log_path: Path, prompt: str | None = None) -> list[dict]:
    results, queue = _load(run_dir)
    decided = {
        e["case_id"]
        for e in read_log(log_path)
        if e["run_id"] == results["run_id"] and e["case_id"]
    }
    return [
        q for q in queue
        if q["case_id"] not in decided and (prompt is None or q["prompt"] == prompt)
    ]


def describe_case(results: dict, case_id: str) -> str:
    prompt_key = case_id.rsplit(":", 1)[0]
    p = next(p for p in results["prompts"] if p["key"] == prompt_key)
    c = next(c for c in p["cases"] if c["case_id"] == case_id)
    t = results["tickets"][c["ticket_id"]]
    failed = [k for k, v in c["checks"].items() if not v] or ["none"]
    hits = [f"{h['rule']} ({h['evidence']})" for h in c["guardrail_hits"]] or ["none"]
    return "\n".join(
        [
            f"== {case_id}",
            f"Ticket: {t['subject']}",
            f"  {t['body']}",
            f"Expected labels: {t['labels']}",
            f"Expected facts:  {', '.join(t['expected_facts'])}",
            "Model output:",
            "  " + c["output"].replace("\n", "\n  "),
            f"Failed checks: {', '.join(failed)}",
            f"Guardrail hits: {', '.join(hits)}",
        ]
    )


def interactive(run_dir: Path, log_path: Path, reviewer_role: str,
                ask: Callable[[str], str] = input, say: Callable[[str], None] = print,
                prompt: str | None = None) -> int:
    """Walk pending cases one by one. Returns the number of decisions recorded."""
    results = read_json(run_dir / "results.json")
    choices = {"a": "approve", "o": "override", "f": "flag"}
    recorded = 0
    for item in pending_items(run_dir, log_path, prompt):
        say(describe_case(results, item["case_id"]))
        say(f"Queued because: {item['reason']}")
        choice = ask("[a]pprove, [o]verride, [f]lag, [s]kip, [q]uit: ").strip().lower()[:1]
        if choice == "q":
            break
        if choice not in choices:
            continue
        reason = ask("Reason: ")
        correction = ask("Correction: ") if choice == "o" else None
        try:
            decide(run_dir, log_path, item["case_id"], choices[choice], reason,
                   reviewer_role, correction)
            recorded += 1
        except DecisionError as err:
            say(f"Not recorded: {err}")
    return recorded
