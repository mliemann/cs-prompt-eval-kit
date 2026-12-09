"""Tiny local server for the review app (standard library only).

Binds to 127.0.0.1 by default. Serves the static UI from this folder and a
small JSON API:

  GET  /api/state      run summary, gate status, review queue with case details
  POST /api/decision   {case_id, decision, reason, role, correction?}
  POST /api/signoff    {prompt, reason, role}

POSTs must be JSON, at most 64 KB, and same-origin when the browser sends an
Origin header. Every write goes through the same functions as the CLI, so
the decision log rules (reason required, hash chain, sign-off conditions)
apply unchanged.
"""

from __future__ import annotations

import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from cs_eval_kit.io import read_json, read_jsonl, read_text, write_text
from cs_eval_kit.review.gate import evaluate_gate
from cs_eval_kit.review.log import DecisionError, latest_case_decisions, read_log, verify_log
from cs_eval_kit.review.workflow import decide, signoff

WEB_DIR = Path(__file__).resolve().parent
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/tokens.css": ("tokens.css", "text/css; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
MAX_BODY = 64 * 1024
HEADLINE = {
    "triage": "category_accuracy",
    "churn_flag": "churn_recall",
    "reply_draft": "rubric_pass_rate",
    "escalation_summary": "rubric_pass_rate",
}


def build_state(run_dir: Path, log_path: Path) -> dict:
    results = read_json(run_dir / "results.json")
    queue = read_jsonl(run_dir / "review_queue.jsonl")
    gate = evaluate_gate(run_dir, log_path)
    decisions = latest_case_decisions(read_log(log_path), results["run_id"])
    cases = {c["case_id"]: c for p in results["prompts"] for c in p["cases"]}
    items = []
    for q in queue:
        c = cases[q["case_id"]]
        t = results["tickets"][c["ticket_id"]]
        items.append(
            {
                **q,
                "decision": decisions.get(q["case_id"]),
                "detail": {
                    "subject": t["subject"],
                    "account": t["account"],
                    "plan_tier": t["plan_tier"],
                    "created_at": t.get("created_at", ""),
                    "body": t["body"],
                    "labels": t["labels"],
                    "expected_facts": t["expected_facts"],
                    "output": c["output"],
                    "failed_checks": [k for k, v in c["checks"].items() if not v],
                    "guardrail_hits": c["guardrail_hits"],
                },
            }
        )
    prompts = []
    for p in results["prompts"]:
        summary = {k: v for k, v in p.items() if k != "cases"}
        metric = HEADLINE[p["task"]]
        summary["headline"] = {"metric": metric, "value": p["metrics"].get(metric)}
        prompts.append(summary)
    return {
        "run_id": results["run_id"],
        "backend": results["backend"],
        "ticket_count": results["ticket_count"],
        "prompts": prompts,
        "gate": gate,
        "queue": items,
        "log_ok": not verify_log(log_path),
    }


def _str(body: dict, key: str, required: bool = True) -> str | None:
    value = body.get(key)
    if value is None or value == "":
        if required:
            raise DecisionError(f"{key} is required")
        return None
    if not isinstance(value, str) or len(value) > 4000:
        raise DecisionError(f"{key} must be a string under 4000 characters")
    return value


def make_handler(run_dir: Path, log_path: Path) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "cspek"
        protocol_version = "HTTP/1.1"  # keep-alive: fewer new connections for local filters to drop

        def log_message(self, fmt: str, *args) -> None:  # quiet by default
            pass

        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self'",
            )
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, data: dict) -> None:
            self._send(status, json.dumps(data).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/api/state":
                self._json(HTTPStatus.OK, build_state(run_dir, log_path))
            elif path in STATIC:
                name, ctype = STATIC[path]
                self._send(HTTPStatus.OK, (WEB_DIR / name).read_bytes(), ctype)
            else:
                self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > MAX_BODY:
                self.close_connection = True
                return self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "too large"})
            # Read the body before any refusal: replying with unread request data
            # makes Windows reset the connection instead of delivering the reply.
            raw = self.rfile.read(length) if length else b""
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                return self._json(HTTPStatus.FORBIDDEN, {"error": "cross-origin request refused"})
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                return self._json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "send JSON"})
            try:
                body = json.loads(raw or b"{}")
                if not isinstance(body, dict):
                    raise DecisionError("body must be a JSON object")
                if path == "/api/decision":
                    decision = _str(body, "decision")
                    if decision not in {"approve", "override", "flag"}:
                        raise DecisionError("decision must be approve, override or flag")
                    decide(run_dir, log_path, _str(body, "case_id"), decision,
                           _str(body, "reason"), _str(body, "role"),
                           _str(body, "correction", required=False))
                elif path == "/api/signoff":
                    signoff(run_dir, log_path, _str(body, "prompt"), _str(body, "reason"),
                            _str(body, "role"))
                else:
                    return self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            except (DecisionError, json.JSONDecodeError) as err:
                return self._json(HTTPStatus.BAD_REQUEST, {"error": str(err)})
            self._json(HTTPStatus.OK, build_state(run_dir, log_path))

    return Handler


def write_snapshot(run_dir: Path, log_path: Path, out_dir: Path) -> Path:
    """Write a read-only copy of the review app with the run's state embedded.

    Opens straight from disk (file://) on any OS, no server needed. Decisions
    can't be recorded from a snapshot; use `cspek serve` or the CLI for that.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in ("tokens.css", "app.css", "app.js"):
        write_text(out_dir / name, read_text(WEB_DIR / name))
    index = read_text(WEB_DIR / "index.html").replace(
        '<script src="app.js"></script>',
        '<script src="state.js"></script>\n  <script src="app.js"></script>',
    )
    write_text(out_dir / "index.html", index)
    state = json.dumps(build_state(run_dir, log_path), ensure_ascii=False, sort_keys=True)
    # Neutralise "</" so embedded ticket or model text can never close the script tag.
    state = state.replace("</", "<\\/")
    write_text(out_dir / "state.js", f"window.CSPEK_STATE = {state};\n")
    return out_dir / "index.html"


class LocalServer(ThreadingHTTPServer):
    # Fail loudly if the port is taken. (SO_REUSEADDR on Windows would let two
    # servers share a port silently.)
    allow_reuse_address = False
    daemon_threads = True


def make_server(run_dir: Path, log_path: Path, host: str = "127.0.0.1",
                port: int = 8775) -> ThreadingHTTPServer:
    return LocalServer((host, port), make_handler(run_dir, log_path))
