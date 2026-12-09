"""Command line: `cspek <command>` or `python -m cs_eval_kit <command>`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from cs_eval_kit.generator import DEFAULT_COUNT, DEFAULT_SEED, generate_tickets
from cs_eval_kit.harness.backends import get_backend
from cs_eval_kit.harness.report import write_reports
from cs_eval_kit.harness.runner import run_eval
from cs_eval_kit.io import read_json, read_jsonl, read_text, write_json, write_jsonl
from cs_eval_kit.prompts import PromptError, load_prompts
from cs_eval_kit.review.gate import evaluate_gate
from cs_eval_kit.review.log import DecisionError, verify_log
from cs_eval_kit.review.workflow import decide, describe_case, interactive, pending_items, signoff

DEFAULT_TICKETS = Path("data") / "tickets.jsonl"
DEFAULT_RUNS = Path("runs")


def _run_dir(args: argparse.Namespace) -> Path:
    runs = Path(args.runs)
    run_id = args.run or (read_text(runs / "LATEST").strip() if (runs / "LATEST").exists() else "")
    if not run_id:
        raise SystemExit("no run found: run `cspek run` first (or pass --run)")
    run_dir = runs / run_id
    if not (run_dir / "results.json").exists():
        raise SystemExit(f"run not found: {run_dir}")
    return run_dir


def _log_path(args: argparse.Namespace) -> Path:
    return Path(args.log) if args.log else Path(args.runs) / "decision-log.jsonl"


def cmd_generate(args: argparse.Namespace) -> int:
    tickets = generate_tickets(seed=args.seed, count=args.count)
    write_jsonl(Path(args.out), tickets)
    print(f"wrote {len(tickets)} synthetic tickets (seed {args.seed}) to {Path(args.out)}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    tickets_path = Path(args.tickets)
    if not tickets_path.exists():
        write_jsonl(tickets_path, generate_tickets())
        print(f"generated default tickets at {tickets_path}")
    tickets = read_jsonl(tickets_path)
    prompts = load_prompts(Path(args.prompts), args.only)
    backend = get_backend(args.backend)
    results = run_eval(tickets, prompts, backend, Path(args.runs))
    run_dir = Path(args.runs) / results["run_id"]
    print(f"run {results['run_id']}  backend={results['backend']}  tickets={len(tickets)}")
    for p in results["prompts"]:
        auto = "pass" if p["automated_pass"] else "FAIL"
        print(f"  {p['key']:<24} automated={auto:<5} queued_for_review={p['review_queue_size']}")
    print(f"report: {run_dir / 'report.html'}")
    return 0


def _print_gate(gate: dict) -> None:
    for key, g in gate.items():
        r = g["review"]
        print(f"  {key:<24} {g['status']:<15} reviewed {r['decided']}/{r['queued']}"
              f"  signed_off={'yes' if r['signed_off'] else 'no'}")
        for reason in g["reasons"]:
            print(f"      - {reason}")


def cmd_gate(args: argparse.Namespace) -> int:
    run_dir = _run_dir(args)
    gate = evaluate_gate(run_dir, _log_path(args))
    write_json(run_dir / "gate.json", gate)
    write_reports(run_dir, read_json(run_dir / "results.json"), gate)
    print(f"release gate for {run_dir.name}:")
    _print_gate(gate)
    if args.prompt:
        if args.prompt not in gate:
            print(f"unknown prompt {args.prompt}")
            return 2
        return 0 if gate[args.prompt]["status"] == "PASS" else 1
    return 0 if all(g["status"] == "PASS" for g in gate.values()) else 1


def cmd_review(args: argparse.Namespace) -> int:
    run_dir = _run_dir(args)
    log = _log_path(args)
    try:
        if args.review_cmd == "list":
            items = pending_items(run_dir, log, args.prompt)
            for q in items:
                print(f"{q['case_id']:<40} {q['reason']}")
            print(f"{len(items)} pending")
        elif args.review_cmd == "show":
            print(describe_case(read_json(run_dir / "results.json"), args.case_id))
        elif args.review_cmd == "decide":
            e = decide(run_dir, log, args.case_id, args.decision, args.reason, args.role,
                       args.correction)
            print(f"recorded #{e['seq']}: {e['decision']} {e['case_id']}")
        elif args.review_cmd == "signoff":
            e = signoff(run_dir, log, args.prompt_key, args.reason, args.role)
            print(f"recorded #{e['seq']}: signoff {e['prompt']}")
        elif args.review_cmd == "start":
            n = interactive(run_dir, log, args.role, prompt=args.prompt)
            print(f"{n} decision(s) recorded")
        elif args.review_cmd == "verify":
            problems = verify_log(log)
            print("decision log OK" if not problems else "\n".join(problems))
            return 1 if problems else 0
    except DecisionError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from cs_eval_kit.web.server import make_server

    run_dir = _run_dir(args)
    server = make_server(run_dir, _log_path(args), args.host, args.port)
    host, port = server.server_address[:2]
    print(f"review app for {run_dir.name}: http://{host}:{port}/  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def cmd_snapshot(args: argparse.Namespace) -> int:
    from cs_eval_kit.web.server import write_snapshot

    run_dir = _run_dir(args)
    out = Path(args.out) if args.out else run_dir / "ui"
    index = write_snapshot(run_dir, _log_path(args), out)
    print(f"read-only review app: {index.resolve().as_uri()}")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    cmd_run(args)
    print()
    args.run, args.prompt = None, None
    cmd_gate(args)
    print("\nNo version can PASS until a human reviews its queue and signs off:")
    print("  cspek serve                          (review app in the browser)")
    print("  cspek review start --role \"CS lead\"  (or review in the terminal)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="cspek", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def run_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--runs", default=str(DEFAULT_RUNS), help="runs directory")
        p.add_argument("--run", default=None, help="run id (default: latest)")
        p.add_argument("--log", default=None,
                       help="decision log (default: <runs>/decision-log.jsonl)")

    g = sub.add_parser("generate", help="write synthetic tickets")
    g.add_argument("--seed", type=int, default=DEFAULT_SEED)
    g.add_argument("--count", type=int, default=DEFAULT_COUNT)
    g.add_argument("--out", default=str(DEFAULT_TICKETS))
    g.set_defaults(func=cmd_generate)

    for name, func, helptext in (("run", cmd_run, "evaluate prompts"),
                                 ("demo", cmd_demo, "run + gate in one go")):
        r = sub.add_parser(name, help=helptext)
        r.add_argument("--tickets", default=str(DEFAULT_TICKETS))
        r.add_argument("--prompts", default="prompts")
        r.add_argument("--backend", default="mock", choices=["mock", "openai"])
        r.add_argument("--only", nargs="*", help="prompt ids or id@version to run")
        run_args(r)
        r.set_defaults(func=func)

    gt = sub.add_parser("gate", help="evaluate the release gate")
    run_args(gt)
    gt.add_argument("--prompt", default=None, help="exit 0 only if this id@version passes")
    gt.set_defaults(func=cmd_gate)

    sv = sub.add_parser("serve", help="open the review app in your browser (local only)")
    run_args(sv)
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8775)
    sv.set_defaults(func=cmd_serve)

    sn = sub.add_parser("snapshot", help="write a read-only review app that opens from disk")
    run_args(sn)
    sn.add_argument("--out", default=None, help="output folder (default: <run>/ui)")
    sn.set_defaults(func=cmd_snapshot)

    rv = sub.add_parser("review", help="human review queue and decision log")
    rsub = rv.add_subparsers(dest="review_cmd", required=True)
    ls = rsub.add_parser("list", help="pending cases")
    ls.add_argument("--prompt", default=None)
    sh = rsub.add_parser("show", help="show one case")
    sh.add_argument("case_id")
    dc = rsub.add_parser("decide", help="record a decision on a case")
    dc.add_argument("case_id")
    dc.add_argument("--decision", required=True, choices=["approve", "override", "flag"])
    dc.add_argument("--reason", required=True)
    dc.add_argument("--role", required=True, help="reviewer role, e.g. 'CS lead' (not a name)")
    dc.add_argument("--correction", default=None)
    so = rsub.add_parser("signoff", help="sign off a prompt version")
    so.add_argument("prompt_key")
    so.add_argument("--reason", required=True)
    so.add_argument("--role", required=True)
    st = rsub.add_parser("start", help="interactive review")
    st.add_argument("--role", required=True)
    st.add_argument("--prompt", default=None)
    rsub.add_parser("verify", help="verify the decision log hash chain")
    for p in (ls, sh, dc, so, st, *rsub.choices.values()):
        if not any(a.dest == "runs" for a in p._actions):
            run_args(p)
    rv.set_defaults(func=cmd_review)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except PromptError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
