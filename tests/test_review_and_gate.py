import json
from datetime import UTC, datetime

import pytest

from cs_eval_kit.io import read_jsonl
from cs_eval_kit.review import (
    DecisionError,
    append_decision,
    decide,
    evaluate_gate,
    interactive,
    pending_items,
    signoff,
    verify_log,
)

ROLE = "CS lead"


def _queue(run_dir, prompt):
    return [q for q in read_jsonl(run_dir / "review_queue.jsonl") if q["prompt"] == prompt]


def _approve_all(run_dir, log, prompt):
    for q in _queue(run_dir, prompt):
        decide(run_dir, log, q["case_id"], "approve", "looks right", ROLE)


def test_log_hash_chain_and_tamper_detection(tmp_path):
    log = tmp_path / "log.jsonl"
    fixed = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    for i in range(3):
        append_decision(log, run_id="run-1", prompt="p@v1", case_id=f"c{i}", decision="approve",
                        reason="ok", reviewer_role=ROLE, now=fixed)
    assert verify_log(log) == []
    entries = read_jsonl(log)
    assert entries[0]["prev_hash"] == "0" * 64
    assert entries[1]["prev_hash"] == entries[0]["hash"]
    assert entries[0]["ts"] == "2026-01-02T03:04:05Z"

    lines = log.read_text(encoding="utf-8").splitlines()
    edited = json.loads(lines[1])
    edited["decision"] = "flag"
    lines[1] = json.dumps(edited, sort_keys=True)
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert any("hash does not match" in p for p in verify_log(log))
    with pytest.raises(DecisionError, match="failed verification"):
        append_decision(log, run_id="run-1", prompt="p@v1", case_id="c9", decision="approve",
                        reason="ok", reviewer_role=ROLE)


def test_deleting_a_line_breaks_the_chain(tmp_path):
    log = tmp_path / "log.jsonl"
    for i in range(3):
        append_decision(log, run_id="r", prompt="p@v1", case_id=f"c{i}", decision="approve",
                        reason="ok", reviewer_role=ROLE)
    lines = log.read_text(encoding="utf-8").splitlines()
    log.write_text(lines[0] + "\n" + lines[2] + "\n", encoding="utf-8")
    assert verify_log(log)


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"decision": "maybe"}, "decision must be"),
        ({"reason": "  "}, "reason is required"),
        ({"reviewer_role": ""}, "reviewer_role"),
        ({"case_id": None}, "needs a case_id"),
        ({"decision": "override"}, "needs a correction"),
    ],
)
def test_invalid_decisions_rejected(tmp_path, kwargs, match):
    base = {"run_id": "r", "prompt": "p@v1", "case_id": "c1", "decision": "approve",
            "reason": "ok", "reviewer_role": ROLE}
    with pytest.raises(DecisionError, match=match):
        append_decision(tmp_path / "log.jsonl", **{**base, **kwargs})


def test_decide_rejects_cases_not_in_queue(run):
    _, run_dir, log = run
    with pytest.raises(DecisionError, match="not in the review queue"):
        decide(run_dir, log, "triage@v2:TCK-9999", "approve", "ok", ROLE)


def test_gate_pending_until_reviewed_and_signed_off(run):
    _, run_dir, log = run
    gate = evaluate_gate(run_dir, log)
    assert gate["triage@v2"]["status"] == "PENDING REVIEW"
    assert gate["triage@v1"]["status"] == "BLOCKED"

    with pytest.raises(DecisionError, match="still pending"):
        signoff(run_dir, log, "triage@v2", "ready", ROLE)
    _approve_all(run_dir, log, "triage@v2")
    assert evaluate_gate(run_dir, log)["triage@v2"]["status"] == "PENDING REVIEW"
    signoff(run_dir, log, "triage@v2", "ready to ship", ROLE)
    gate = evaluate_gate(run_dir, log)
    assert gate["triage@v2"]["status"] == "PASS"
    assert gate["triage@v2"]["reasons"] == []
    assert gate["reply_draft@v2"]["status"] == "PENDING REVIEW"


def test_flag_blocks_and_a_later_decision_supersedes(run):
    _, run_dir, log = run
    _approve_all(run_dir, log, "reply_draft@v2")
    first = _queue(run_dir, "reply_draft@v2")[0]["case_id"]
    decide(run_dir, log, first, "flag", "tone is off for this customer", ROLE)
    assert evaluate_gate(run_dir, log)["reply_draft@v2"]["status"] == "BLOCKED"
    with pytest.raises(DecisionError, match="flagged"):
        signoff(run_dir, log, "reply_draft@v2", "ship", ROLE)
    decide(run_dir, log, first, "override", "fine after edit", ROLE,
           correction="Use the softer opening line.")
    signoff(run_dir, log, "reply_draft@v2", "ship", ROLE)
    g = evaluate_gate(run_dir, log)["reply_draft@v2"]
    assert g["status"] == "PASS"
    assert g["review"]["overridden"] == [first]


def test_signoff_refused_when_automation_failed(run):
    _, run_dir, log = run
    _approve_all(run_dir, log, "reply_draft@v1")
    with pytest.raises(DecisionError, match="automated thresholds"):
        signoff(run_dir, log, "reply_draft@v1", "ship anyway", ROLE)
    assert evaluate_gate(run_dir, log)["reply_draft@v1"]["status"] == "BLOCKED"


def test_tampered_log_blocks_gate(run):
    _, run_dir, log = run
    _approve_all(run_dir, log, "triage@v2")
    signoff(run_dir, log, "triage@v2", "ship", ROLE)
    text = log.read_text(encoding="utf-8").replace("looks right", "looks wrong", 1)
    log.write_text(text, encoding="utf-8")
    g = evaluate_gate(run_dir, log)["triage@v2"]
    assert g["status"] == "BLOCKED"
    assert "decision log failed verification" in g["reasons"]


def test_interactive_review(run):
    _, run_dir, log = run
    pending = pending_items(run_dir, log, "churn_flag@v1")
    answers = iter(["a", "approved", "s", "o", "label should be false", "churn_risk=false", "q"])
    shown = []
    n = interactive(run_dir, log, ROLE, ask=lambda _: next(answers), say=shown.append,
                    prompt="churn_flag@v1")
    assert n == 2
    assert any(pending[0]["case_id"] in s for s in shown)
    decisions = [e["decision"] for e in read_jsonl(log)]
    assert decisions == ["approve", "override"]
    assert len(pending_items(run_dir, log, "churn_flag@v1")) == len(pending) - 2
