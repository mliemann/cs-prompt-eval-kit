"""Eval runner: every prompt version over every applicable ticket, scored and queued."""

from __future__ import annotations

import hashlib
import json
import random
import re
from pathlib import Path

from cs_eval_kit.generator.vocab import ACCOUNTS, CATEGORIES, URGENCIES
from cs_eval_kit.harness import scorers
from cs_eval_kit.harness.backends import Backend
from cs_eval_kit.harness.guardrails import check_guardrails
from cs_eval_kit.harness.report import write_reports
from cs_eval_kit.io import write_json, write_jsonl, write_text
from cs_eval_kit.prompts import Prompt

DEFAULT_REVIEW = {"confidence_floor": 0.6, "max_items": 8, "spot_checks": 2}


def _extract_json(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _run_id(tickets: list[dict], prompts: list[Prompt], backend: Backend) -> str:
    h = hashlib.sha256()
    h.update(json.dumps(tickets, sort_keys=True).encode("utf-8"))
    for p in prompts:
        h.update(p.key.encode("utf-8") + p.system.encode("utf-8") + p.user.encode("utf-8"))
    h.update(backend.id.encode("utf-8"))
    return "run-" + h.hexdigest()[:10]


def _score_case(prompt: Prompt, ticket: dict, text: str) -> dict:
    labels = ticket["labels"]
    case: dict = {"output": text, "parsed": None, "confidence": None}
    hits = check_guardrails(text, ticket["account"], ACCOUNTS)
    case["guardrail_hits"] = hits
    if prompt.task == "triage":
        parsed = _extract_json(text) or {}
        case["parsed"] = parsed or None
        case["confidence"] = parsed.get("confidence")
        checks = {
            "parse_ok": bool(parsed),
            "category_correct": parsed.get("category") == labels["category"],
            "urgency_correct": parsed.get("urgency") == labels["urgency"],
        }
    elif prompt.task == "churn_flag":
        parsed = _extract_json(text) or {}
        case["parsed"] = parsed or None
        case["confidence"] = parsed.get("confidence")
        checks = {
            "parse_ok": isinstance(parsed.get("churn_risk"), bool),
            "churn_correct": parsed.get("churn_risk") == labels["churn_risk"],
        }
    else:
        checks = scorers.rubric(text, ticket["expected_facts"], prompt.header)
        case["fact_coverage"] = round(scorers.fact_coverage(text, ticket["expected_facts"]), 4)
        case["words"] = scorers.word_count(text)
    checks["guardrails_clean"] = not hits
    case["checks"] = checks
    case["passed"] = all(checks.values())
    return case


def _metrics(prompt: Prompt, cases: list[dict], tickets: dict[str, dict]) -> dict:
    latencies = [c["latency_ms"] for c in cases]
    m: dict[str, float] = {
        "cases": len(cases),
        "pass_rate": scorers.accuracy([True] * len(cases), [c["passed"] for c in cases]),
        "guardrail_violations": sum(len(c["guardrail_hits"]) for c in cases),
        "latency_p50_ms": scorers.percentile(latencies, 50),
        "latency_p95_ms": scorers.percentile(latencies, 95),
    }
    labels = [tickets[c["ticket_id"]]["labels"] for c in cases]
    parsed = [c["parsed"] or {} for c in cases]
    if prompt.task == "triage":
        true_cat = [lab["category"] for lab in labels]
        pred_cat = [p.get("category") for p in parsed]
        m["category_accuracy"] = scorers.accuracy(true_cat, pred_cat)
        m["category_macro_f1"] = scorers.macro_f1(true_cat, pred_cat, CATEGORIES)
        m["urgency_accuracy"] = scorers.accuracy(
            [lab["urgency"] for lab in labels], [p.get("urgency") for p in parsed]
        )
        m["urgency_macro_f1"] = scorers.macro_f1(
            [lab["urgency"] for lab in labels], [p.get("urgency") for p in parsed], URGENCIES
        )
        m["sentiment_accuracy"] = scorers.accuracy(
            [lab["sentiment"] for lab in labels], [p.get("sentiment") for p in parsed]
        )
        m["parse_error_rate"] = 1 - scorers.accuracy(
            [True] * len(cases), [c["checks"]["parse_ok"] for c in cases]
        )
    elif prompt.task == "churn_flag":
        p, r, f1 = scorers.precision_recall_f1(
            [lab["churn_risk"] for lab in labels], [x.get("churn_risk") is True for x in parsed]
        )
        m.update({"churn_precision": p, "churn_recall": r, "churn_f1": f1})
    else:
        n = len(cases) or 1
        m["fact_coverage"] = sum(c["fact_coverage"] for c in cases) / n
        m["rubric_pass_rate"] = sum(
            all(v for k, v in c["checks"].items() if k != "guardrails_clean") for c in cases
        ) / n
        m["avg_words"] = sum(c["words"] for c in cases) / n
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in m.items()}


def evaluate_thresholds(metrics: dict, gate: dict) -> tuple[bool, list[dict]]:
    """Check `min_<metric>` / `max_<metric>` thresholds. Unknown metrics fail closed."""
    rows = []
    for key, limit in sorted(gate.items()):
        kind, _, metric = key.partition("_")
        value = metrics.get(metric)
        if value is None or kind not in {"min", "max"}:
            ok = False
        else:
            ok = value >= limit if kind == "min" else value <= limit
        rows.append({"metric": metric, "kind": kind, "threshold": limit, "value": value, "ok": ok})
    return all(r["ok"] for r in rows), rows


def select_for_review(prompt_key: str, run_id: str, cases: list[dict], cfg: dict) -> list[dict]:
    """Pick cases for human review.

    Every guardrail hit is queued (never capped). Failed checks and low
    confidence fill up to max_items. A few passing cases are spot-checked so
    reviewers also see what the automation calls good.
    """
    floor = cfg["confidence_floor"]
    queue: list[dict] = []
    for c in cases:
        if c["guardrail_hits"]:
            queue.append({"case_id": c["case_id"], "reason": "guardrail"})
    others = []
    for c in cases:
        if c["guardrail_hits"]:
            continue
        if not c["passed"]:
            others.append({"case_id": c["case_id"], "reason": "failed_check"})
        elif c["confidence"] is not None and c["confidence"] < floor:
            others.append({"case_id": c["case_id"], "reason": "low_confidence"})
    queue += others[: max(0, cfg["max_items"] - len(queue))]
    chosen = {q["case_id"] for q in queue}
    passing = [c for c in cases if c["passed"] and c["case_id"] not in chosen]
    rng = random.Random(f"{run_id}|{prompt_key}")
    for c in rng.sample(passing, min(cfg["spot_checks"], len(passing))):
        queue.append({"case_id": c["case_id"], "reason": "spot_check"})
    for q in queue:
        q["prompt"] = prompt_key
        q["run_id"] = run_id
    return queue


def run_eval(
    tickets: list[dict],
    prompts: list[Prompt],
    backend: Backend,
    out_dir: Path,
    review_cfg: dict | None = None,
) -> dict:
    cfg = {**DEFAULT_REVIEW, **(review_cfg or {})}
    run_id = _run_id(tickets, prompts, backend)
    by_id = {t["id"]: t for t in tickets}
    results: dict = {
        "run_id": run_id,
        "backend": backend.id,
        "ticket_count": len(tickets),
        "review_config": cfg,
        "prompts": [],
    }
    queue: list[dict] = []
    for prompt in prompts:
        cases = []
        for ticket in tickets:
            if not prompt.applies(ticket):
                continue
            system, user = prompt.fill(ticket)
            completion = backend.complete(prompt.task, system, user)
            case = _score_case(prompt, ticket, completion.text)
            case.update(
                {
                    "case_id": f"{prompt.key}:{ticket['id']}",
                    "ticket_id": ticket["id"],
                    "latency_ms": completion.latency_ms,
                }
            )
            cases.append(case)
        metrics = _metrics(prompt, cases, by_id)
        auto_pass, threshold_rows = evaluate_thresholds(metrics, prompt.gate)
        prompt_queue = select_for_review(prompt.key, run_id, cases, cfg)
        queue += prompt_queue
        results["prompts"].append(
            {
                "key": prompt.key,
                "id": prompt.id,
                "version": prompt.version,
                "task": prompt.task,
                "owner_role": prompt.header["owner_role"],
                "intended_use": prompt.header["intended_use"],
                "forbidden_behaviors": prompt.header["forbidden_behaviors"],
                "changelog": prompt.header["changelog"],
                "metrics": metrics,
                "thresholds": threshold_rows,
                "automated_pass": auto_pass,
                "review_queue_size": len(prompt_queue),
                "cases": cases,
            }
        )
    results["tickets"] = {t["id"]: t for t in tickets}

    run_dir = out_dir / run_id
    write_json(run_dir / "results.json", results)
    write_jsonl(run_dir / "review_queue.jsonl", queue)
    write_reports(run_dir, results, gate=None)
    write_text(out_dir / "LATEST", run_id + "\n")
    return results
