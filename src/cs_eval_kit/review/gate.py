"""Release gate: a prompt version ships only when automation AND humans agree.

PASS requires all of:
  1. every automated threshold in the prompt's [gate] header is met;
  2. every case in the human review queue has a decision, and none is "flag";
  3. a "signoff" entry exists for that prompt version in this run;
  4. the decision log's hash chain verifies.
"""

from __future__ import annotations

from pathlib import Path

from cs_eval_kit.io import read_json, read_jsonl
from cs_eval_kit.review.log import latest_case_decisions, read_log, signoffs, verify_log


def review_state(queue: list[dict], entries: list[dict], run_id: str, prompt: str) -> dict:
    decided = latest_case_decisions(entries, run_id)
    items = [q for q in queue if q["prompt"] == prompt]
    pending = [q["case_id"] for q in items if q["case_id"] not in decided]
    flagged = [
        q["case_id"] for q in items if decided.get(q["case_id"], {}).get("decision") == "flag"
    ]
    overridden = [
        q["case_id"] for q in items if decided.get(q["case_id"], {}).get("decision") == "override"
    ]
    return {
        "queued": len(items),
        "decided": len(items) - len(pending),
        "pending": pending,
        "flagged": flagged,
        "overridden": overridden,
        "signed_off": prompt in signoffs(entries, run_id),
    }


def evaluate_gate(run_dir: Path, log_path: Path) -> dict[str, dict]:
    results = read_json(run_dir / "results.json")
    queue = read_jsonl(run_dir / "review_queue.jsonl")
    entries = read_log(log_path)
    chain_problems = verify_log(log_path)
    run_id = results["run_id"]
    out = {}
    for p in results["prompts"]:
        state = review_state(queue, entries, run_id, p["key"])
        reasons = []
        if not p["automated_pass"]:
            missed = [r["metric"] for r in p["thresholds"] if not r["ok"]]
            reasons.append("automated thresholds missed: " + ", ".join(missed))
        if state["pending"]:
            reasons.append(f"{len(state['pending'])} review case(s) still pending")
        if state["flagged"]:
            reasons.append(f"{len(state['flagged'])} case(s) flagged by a reviewer")
        if not state["signed_off"]:
            reasons.append("no human sign-off recorded")
        if chain_problems:
            reasons.append("decision log failed verification")
        if not reasons:
            status = "PASS"
        elif not p["automated_pass"] or state["flagged"] or chain_problems:
            status = "BLOCKED"
        else:
            status = "PENDING REVIEW"
        out[p["key"]] = {"status": status, "reasons": reasons, "review": state}
    return out
