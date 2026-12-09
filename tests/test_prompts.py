from pathlib import Path

import pytest

from cs_eval_kit.prompts import REQUIRED_FIELDS, PromptError, load_prompts, parse_prompt

from .conftest import PROMPTS


def test_all_prompts_load_with_governance_header(prompts):
    assert {p.key for p in prompts} >= {"triage@v1", "triage@v2", "reply_draft@v2",
                                        "churn_flag@v1", "escalation_summary@v2"}
    for p in prompts:
        for f in REQUIRED_FIELDS:
            assert f in p.header, (p.key, f)
        assert p.header["forbidden_behaviors"]
        assert "placeholder" in p.header["owner_role"].lower()
        assert p.gate, p.key
        assert p.path.parent.name == p.id and p.path.stem == p.version


def test_free_text_prompts_forbid_refund_promises(prompts):
    for p in prompts:
        if p.task in {"reply_draft", "escalation_summary", "churn_flag"}:
            joined = " ".join(p.header["forbidden_behaviors"]).lower()
            assert "refund" in joined, p.key


def test_fill_completes_ticket(prompts, tickets):
    p = next(p for p in prompts if p.key == "reply_draft@v2")
    system, user = p.fill(tickets[0])
    assert tickets[0]["id"] in user and tickets[0]["body"] in user
    assert "{" not in user
    assert system == p.system


def test_only_filter(prompts):
    only = load_prompts(PROMPTS, ["triage@v2", "churn_flag"])
    assert [p.key for p in only] == ["churn_flag@v1", "triage@v2"]
    with pytest.raises(PromptError):
        load_prompts(PROMPTS, ["nope@v9"])


def test_missing_header_field_is_rejected():
    text = '+++\nid = "x"\nversion = "v1"\n+++\n### system\nhi\n### user\n{body}\n'
    with pytest.raises(PromptError, match="governance header missing"):
        parse_prompt(text, Path("x/v1.md"))


def test_crlf_files_parse(prompts):
    p = prompts[0]
    raw = p.path.read_text(encoding="utf-8").replace("\n", "\r\n")
    assert parse_prompt(raw, p.path).system == p.system
