"""Markdown and static HTML reports for a run (and its gate status, when known)."""

from __future__ import annotations

import html
from pathlib import Path

from cs_eval_kit.io import read_text, write_text

KEY_METRICS = {
    "triage": ["category_accuracy", "category_macro_f1", "urgency_accuracy"],
    "churn_flag": ["churn_precision", "churn_recall"],
    "reply_draft": ["fact_coverage", "rubric_pass_rate", "guardrail_violations"],
    "escalation_summary": ["fact_coverage", "rubric_pass_rate", "guardrail_violations"],
}


def _fmt(value) -> str:
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


def _status(p: dict, gate: dict | None) -> tuple[str, str]:
    auto = "pass" if p["automated_pass"] else "FAIL"
    if gate is None:
        return auto, f"pending ({p['review_queue_size']} cases)"
    g = gate[p["key"]]
    return auto, g["status"]


def markdown_report(results: dict, gate: dict | None) -> str:
    out = [
        f"# Eval report: {results['run_id']}",
        "",
        f"Backend: `{results['backend']}` · Tickets: {results['ticket_count']} (synthetic)",
        "",
        "| Prompt | Task | Key metrics | Automated | Release gate |",
        "|---|---|---|---|---|",
    ]
    for p in results["prompts"]:
        keys = KEY_METRICS[p["task"]]
        metrics = ", ".join(f"{k}={_fmt(p['metrics'][k])}" for k in keys)
        auto, release = _status(p, gate)
        out.append(f"| `{p['key']}` | {p['task']} | {metrics} | {auto} | {release} |")
    out += ["", "## Thresholds", ""]
    for p in results["prompts"]:
        out += [f"### `{p['key']}`", "", f"_{p['changelog']}_", ""]
        out += ["| Metric | Value | Threshold | OK |", "|---|---|---|---|"]
        for r in p["thresholds"]:
            sign = ">=" if r["kind"] == "min" else "<="
            ok = "yes" if r["ok"] else "**no**"
            out.append(f"| {r['metric']} | {_fmt(r['value'])} | {sign} {r['threshold']} | {ok} |")
        lat = p["metrics"]
        out += [
            "",
            f"Latency p50 {_fmt(lat['latency_p50_ms'])} ms, p95 {_fmt(lat['latency_p95_ms'])} ms."
            f" Queued for human review: {p['review_queue_size']}.",
        ]
        if gate is not None and gate[p["key"]]["reasons"]:
            out.append("")
            out += [f"- {reason}" for reason in gate[p["key"]]["reasons"]]
        out.append("")
    return "\n".join(out).rstrip() + "\n"


TOKENS_CSS = Path(__file__).resolve().parent.parent / "web" / "tokens.css"
REPORT_CSS = """
main{max-width:var(--page);margin:0 auto;padding:2rem var(--gutter) 3rem}
.tiles{display:grid;gap:1.25rem;grid-template-columns:repeat(auto-fit,minmax(min(100%,19rem),1fr));
margin:0 0 1rem;padding:0;list-style:none}
.tile h3{margin:0 0 .5rem;font-size:1rem}.tile p{margin:.2rem 0}
section{margin-top:2rem}
"""


def _cls(text: str) -> str:
    t = text.lower()
    if t.startswith("pass"):
        return "chip pass"
    if t.startswith(("fail", "blocked")):
        return "chip blocked"
    return "chip pending"


def html_report(results: dict, gate: dict | None) -> str:
    e = html.escape
    tiles = []
    for p in results["prompts"]:
        keys = KEY_METRICS[p["task"]]
        metrics = "".join(f"<p>{e(k)} = <strong>{e(_fmt(p['metrics'][k]))}</strong></p>"
                          for k in keys)
        auto, release = _status(p, gate)
        tiles.append(
            f"<li class='frame tile'><h3><code>{e(p['key'])}</code></h3>"
            f"<p class='meta'>{e(p['task'])}</p>{metrics}"
            f"<p>Automated <span class='{_cls(auto)}'>{e(auto)}</span></p>"
            f"<p>Release gate <span class='{_cls(release)}'>{e(release)}</span></p></li>"
        )
    failed = []
    for p in results["prompts"]:
        for c in p["cases"]:
            if c["passed"]:
                continue
            bad = [k for k, v in c["checks"].items() if not v]
            hits = "; ".join(f"{h['rule']}: {h['evidence']}" for h in c["guardrail_hits"])
            failed.append(
                f"<tr><td><code>{e(c['case_id'])}</code></td><td>{e(', '.join(bad))}</td>"
                f"<td>{e(hits)}</td><td><pre>{e(c['output'])}</pre></td></tr>"
            )
    failed_html = "".join(failed[:60]) or "<tr><td colspan='4'>None</td></tr>"
    css = read_text(TOKENS_CSS) + REPORT_CSS
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>Eval report {e(results['run_id'])}</title><style>{css}</style></head><body><main>"
        f"<h1>Eval report</h1><p class='meta'><code>{e(results['run_id'])}</code> · backend "
        f"<code>{e(results['backend'])}</code> · {results['ticket_count']} synthetic tickets</p>"
        "<span class='rule'></span>"
        "<section><div class='section-title'><span class='numeral'>I</span><h2>Prompt versions</h2>"
        f"</div><ul class='tiles'>{''.join(tiles)}</ul></section>"
        "<section><div class='section-title'><span class='numeral'>II</span>"
        "<h2>Failed cases (first 60)</h2></div><div class='frame'><table>"
        "<tr><th>Case</th><th>Failed checks</th><th>Guardrail hits</th><th>Output</th></tr>"
        f"{failed_html}</table></div></section></main></body></html>\n"
    )

def write_reports(run_dir: Path, results: dict, gate: dict | None) -> None:
    write_text(run_dir / "report.md", markdown_report(results, gate))
    write_text(run_dir / "report.html", html_report(results, gate))
