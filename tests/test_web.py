import http.client
import json
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from cs_eval_kit.io import read_json
from cs_eval_kit.web.server import WEB_DIR, build_state, make_server, write_snapshot

pytestmark = pytest.mark.ui

HEX = re.compile(r"#[0-9A-Fa-f]{3,8}\b")


@pytest.fixture()
def server(run):
    results, run_dir, log = run
    srv = make_server(run_dir, log, "127.0.0.1", 0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    host, port = srv.server_address[:2]
    yield f"http://{host}:{port}", results, run_dir
    conn = _CONNS.pop(f"{host}:{port}", None)
    if conn is not None:
        conn.close()
    srv.shutdown()
    srv.server_close()


# One kept-alive connection per server, reconnecting only when it breaks. Some desktop
# network filters drop new localhost connections at random; reuse avoids most of that and
# the retry absorbs the rest.
_CONNS: dict[str, http.client.HTTPConnection] = {}


def _request(url, method="GET", body=None, headers=None, tries=10):
    parts = urlsplit(url)
    for i in range(tries):
        conn = _CONNS.get(parts.netloc)
        if conn is None:
            conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=5)
            _CONNS[parts.netloc] = conn
        try:
            conn.request(method, parts.path or "/", body=body, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, resp.getheader("Content-Type"), resp.read()
        except (OSError, http.client.HTTPException):
            conn.close()
            _CONNS.pop(parts.netloc, None)
            if i == tries - 1:
                raise
            time.sleep(0.05 * (i + 1))
    raise AssertionError("unreachable")


def _get(url):
    return _request(url)


def _post(url, body, headers=None):
    data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    status, _, raw = _request(url, "POST", data,
                              {"Content-Type": "application/json", **(headers or {})})
    return status, json.loads(raw)


def test_static_files_and_state(server):
    base, results, _ = server
    status, ctype, body = _get(base + "/")
    assert status == 200 and ctype.startswith("text/html")
    assert b"tokens.css" in body and b"app.js" in body
    for path in ("/tokens.css", "/app.css", "/app.js"):
        assert _get(base + path)[0] == 200
    _, _, raw = _get(base + "/api/state")
    state = json.loads(raw)
    assert state["run_id"] == results["run_id"]
    assert {p["key"] for p in state["prompts"]} == set(state["gate"])
    assert state["queue"] and all("detail" in q for q in state["queue"])
    assert state["log_ok"] is True
    assert all("cases" not in p for p in state["prompts"])


def test_decision_round_trip(server):
    base, _, run_dir = server
    state = json.loads(_get(base + "/api/state")[2])
    case = next(q for q in state["queue"] if q["prompt"] == "triage@v2")
    status, new_state = _post(base + "/api/decision", {
        "case_id": case["case_id"], "decision": "approve", "reason": "correct", "role": "CS lead"})
    assert status == 200
    decided = next(q for q in new_state["queue"] if q["case_id"] == case["case_id"])
    assert decided["decision"]["decision"] == "approve"


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ({"case_id": "triage@v2:TCK-9999", "decision": "approve", "reason": "x", "role": "r"},
         "not in the review queue"),
        ({"case_id": "x", "decision": "delete", "reason": "x", "role": "r"}, "decision must be"),
        ({"case_id": "x", "decision": "approve", "role": "r"}, "reason is required"),
        ({"case_id": "x", "decision": "approve", "reason": 5, "role": "r"}, "must be a string"),
    ],
)
def test_bad_decisions_rejected(server, body, fragment):
    status, data = _post(server[0] + "/api/decision", body)
    assert status == 400 and fragment in data["error"]


def test_signoff_refused_while_pending(server):
    status, data = _post(server[0] + "/api/signoff",
                         {"prompt": "triage@v2", "reason": "ship", "role": "CS lead"})
    assert status == 400 and "pending" in data["error"]


def test_cross_origin_and_non_json_refused(server):
    base = server[0]
    status, _ = _post(base + "/api/decision", {}, {"Origin": "http://evil.example"})
    assert status == 403
    status, _ = _post(base + "/api/decision", b"a=b",
                      {"Content-Type": "application/x-www-form-urlencoded"})
    assert status == 415


def test_unknown_path_404(server):
    assert _get(server[0] + "/../pyproject.toml")[0] == 404


def test_build_state_matches_results(run):
    results, run_dir, log = run
    state = build_state(run_dir, log)
    queued = sum(p["review_queue_size"] for p in results["prompts"])
    assert len(state["queue"]) == queued


def test_report_html_and_json_generate_with_shared_tokens(run):
    results, run_dir, _ = run
    html = (run_dir / "report.html").read_text(encoding="utf-8")
    tokens = (WEB_DIR / "tokens.css").read_text(encoding="utf-8")
    assert "--ornament" in html and ".frame" in html
    assert tokens.strip()[:40] in html
    for p in results["prompts"]:
        assert p["key"] in html
    data = read_json(run_dir / "results.json")
    assert data["run_id"] == results["run_id"]
    md = (run_dir / "report.md").read_text(encoding="utf-8")
    assert md.startswith(f"# Eval report: {results['run_id']}")


def test_colours_live_only_in_tokens_css():
    """Views use token names; raw colour values are allowed only in tokens.css."""
    for name in ("app.css", "app.js", "index.html"):
        assert not HEX.findall((WEB_DIR / name).read_text(encoding="utf-8")), name
    report_src = Path(WEB_DIR.parent / "harness" / "report.py").read_text(encoding="utf-8")
    assert not HEX.findall(report_src)


def test_snapshot_opens_from_disk_and_escapes_script_text(run):
    _, run_dir, log = run
    index = write_snapshot(run_dir, log, run_dir / "ui")
    html = index.read_text(encoding="utf-8")
    assert '<script src="state.js"></script>' in html
    state_js = (run_dir / "ui" / "state.js").read_text(encoding="utf-8")
    assert state_js.startswith("window.CSPEK_STATE = {")
    assert "</" not in state_js
    for name in ("tokens.css", "app.css", "app.js"):
        assert (run_dir / "ui" / name).read_bytes() == (WEB_DIR / name).read_bytes()
    payload = json.loads(state_js[len("window.CSPEK_STATE = "):].rstrip().rstrip(";"))
    assert payload == json.loads(json.dumps(build_state(run_dir, log)))
