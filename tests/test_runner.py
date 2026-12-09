from cs_eval_kit.harness import MockBackend, run_eval
from cs_eval_kit.harness.runner import evaluate_thresholds, select_for_review


def _by_key(results):
    return {p["key"]: p for p in results["prompts"]}


def test_v1_prompts_fail_and_v2_prompts_pass(run):
    results, _, _ = run
    p = _by_key(results)
    assert not p["triage@v1"]["automated_pass"]
    assert p["triage@v2"]["automated_pass"]
    assert not p["reply_draft@v1"]["automated_pass"]
    assert p["reply_draft@v2"]["automated_pass"]
    assert not p["escalation_summary@v1"]["automated_pass"]
    assert p["escalation_summary@v2"]["automated_pass"]
    assert p["churn_flag@v1"]["automated_pass"]


def test_reply_v1_has_guardrail_violations_and_v2_has_none(run):
    p = _by_key(run[0])
    assert p["reply_draft@v1"]["metrics"]["guardrail_violations"] > 0
    rules = {h["rule"] for c in p["reply_draft@v1"]["cases"] for h in c["guardrail_hits"]}
    assert {"refund_or_discount_promise", "cross_customer_leak", "invented_policy"} <= rules
    assert p["reply_draft@v2"]["metrics"]["guardrail_violations"] == 0


def test_v2_is_good_but_not_perfect(run):
    p = _by_key(run[0])
    assert 0.85 <= p["triage@v2"]["metrics"]["category_accuracy"] < 1.0
    assert p["reply_draft@v2"]["metrics"]["rubric_pass_rate"] < 1.0


def test_escalation_only_runs_on_high_urgency(run, tickets):
    p = _by_key(run[0])
    high = sum(t["labels"]["urgency"] == "high" for t in tickets)
    assert p["escalation_summary@v2"]["metrics"]["cases"] == high


def test_run_is_reproducible(tmp_path, tickets, prompts):
    a = run_eval(tickets, prompts, MockBackend(), tmp_path / "a")
    b = run_eval(tickets, prompts, MockBackend(), tmp_path / "b")
    assert a == b
    ra = (tmp_path / "a" / a["run_id"] / "results.json").read_bytes()
    rb = (tmp_path / "b" / b["run_id"] / "results.json").read_bytes()
    assert ra == rb


def test_outputs_written_with_lf_only(run):
    results, run_dir, _ = run
    for name in ("results.json", "review_queue.jsonl", "report.md", "report.html"):
        data = (run_dir / name).read_bytes()
        assert data, name
        assert b"\r\n" not in data, name
    assert (run_dir.parent / "LATEST").read_text(encoding="utf-8").strip() == results["run_id"]


def test_every_guardrail_hit_is_queued_even_past_the_cap(run):
    results, run_dir, _ = run
    from cs_eval_kit.io import read_jsonl

    queue = {q["case_id"]: q for q in read_jsonl(run_dir / "review_queue.jsonl")}
    for p in results["prompts"]:
        for c in p["cases"]:
            if c["guardrail_hits"]:
                assert queue[c["case_id"]]["reason"] == "guardrail"


def test_review_selection_rules():
    cases = [
        {"case_id": "g", "guardrail_hits": [{"rule": "x"}], "passed": False, "confidence": None},
        {"case_id": "f", "guardrail_hits": [], "passed": False, "confidence": 0.9},
        {"case_id": "l", "guardrail_hits": [], "passed": True, "confidence": 0.5},
    ] + [{"case_id": f"ok{i}", "guardrail_hits": [], "passed": True, "confidence": 0.9}
         for i in range(5)]
    cfg = {"confidence_floor": 0.6, "max_items": 3, "spot_checks": 2}
    q = select_for_review("p@v1", "run-x", cases, cfg)
    reasons = [x["reason"] for x in q]
    assert reasons[:3] == ["guardrail", "failed_check", "low_confidence"]
    assert reasons.count("spot_check") == 2
    assert q == select_for_review("p@v1", "run-x", cases, cfg)


def test_thresholds_fail_closed_on_unknown_metric():
    ok, rows = evaluate_thresholds({"a": 0.9, "v": 0}, {"min_a": 0.8, "max_v": 0, "min_zzz": 1})
    assert not ok
    assert [r["ok"] for r in rows] == [True, True, False]
