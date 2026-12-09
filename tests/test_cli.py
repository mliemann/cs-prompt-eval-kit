from cs_eval_kit.cli import main
from cs_eval_kit.io import read_jsonl

from .conftest import PROMPTS


def test_end_to_end_cli(tmp_path, capsys):
    runs = str(tmp_path / "runs")
    tickets = str(tmp_path / "data" / "tickets.jsonl")
    common = ["--runs", runs]

    assert main(["generate", "--out", tickets, "--count", "36", "--seed", "3"]) == 0
    assert len(read_jsonl(tmp_path / "data" / "tickets.jsonl")) == 36
    assert main(["run", "--tickets", tickets, "--prompts", str(PROMPTS),
                 "--only", "triage@v2", *common]) == 0
    out = capsys.readouterr().out
    assert "triage@v2" in out and "report:" in out

    assert main(["gate", *common]) == 1
    assert main(["review", "list", *common]) == 0
    listed = capsys.readouterr().out.splitlines()
    case_ids = [line.split()[0] for line in listed if line.startswith("triage@v2:")]
    assert case_ids
    assert main(["review", "show", case_ids[0], *common]) == 0
    assert "Model output" in capsys.readouterr().out
    for cid in case_ids:
        assert main(["review", "decide", cid, "--decision", "approve", "--reason", "ok",
                     "--role", "CS lead", *common]) == 0
    assert main(["review", "signoff", "triage@v2", "--reason", "ready", "--role", "CS lead",
                 *common]) == 0
    assert main(["review", "verify", *common]) == 0
    assert main(["gate", "--prompt", "triage@v2", *common]) == 0
    assert "PASS" in capsys.readouterr().out


def test_review_errors_return_2(tmp_path, capsys):
    common = ["--runs", str(tmp_path / "runs")]
    main(["run", "--tickets", str(tmp_path / "t.jsonl"), "--prompts", str(PROMPTS),
          "--only", "churn_flag", *common])
    assert main(["review", "signoff", "churn_flag@v1", "--reason", "x", "--role", "r",
                 *common]) == 2
    assert "pending" in capsys.readouterr().err


def test_demo_runs(tmp_path, capsys):
    assert main(["demo", "--tickets", str(tmp_path / "t.jsonl"), "--prompts", str(PROMPTS),
                 "--runs", str(tmp_path / "runs")]) == 0
    out = capsys.readouterr().out
    assert "PENDING REVIEW" in out and "BLOCKED" in out
