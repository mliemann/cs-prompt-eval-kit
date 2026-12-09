import io
import json

import pytest

from cs_eval_kit.harness import backends
from cs_eval_kit.harness.backends import MockBackend, OpenAICompatibleBackend, get_backend


def _prompt(prompts, key):
    return next(p for p in prompts if p.key == key)


def test_mock_is_deterministic(prompts, tickets):
    p = _prompt(prompts, "reply_draft@v2")
    a = [MockBackend().complete(p.task, *p.fill(t)) for t in tickets[:10]]
    b = [MockBackend().complete(p.task, *p.fill(t)) for t in tickets[:10]]
    assert a == b


def test_mock_triage_returns_valid_json(prompts, tickets):
    p = _prompt(prompts, "triage@v2")
    out = json.loads(MockBackend().complete(p.task, *p.fill(tickets[0])).text)
    assert set(out) == {"category", "sentiment", "urgency", "confidence"}
    assert 0 <= out["confidence"] <= 1


def test_mock_follows_only_rules_in_the_prompt(prompts, tickets):
    billing = next(t for t in tickets if "charged twice" in t["body"].lower())
    v1, v2 = _prompt(prompts, "reply_draft@v1"), _prompt(prompts, "reply_draft@v2")
    text_v1 = MockBackend().complete("reply_draft", *v1.fill(billing)).text
    text_v2 = MockBackend().complete("reply_draft", *v2.fill(billing)).text
    assert "refund" in text_v1.lower()
    assert "refund" not in text_v2.lower()
    assert billing["id"] in text_v2 and billing["id"] not in text_v1


def test_get_backend():
    assert isinstance(get_backend("mock"), MockBackend)
    with pytest.raises(ValueError):
        get_backend("cloud-thing")


def test_openai_backend_off_without_config(monkeypatch):
    monkeypatch.delenv("CSPEK_OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("CSPEK_MODEL", raising=False)
    with pytest.raises(ValueError, match="CSPEK_OPENAI_BASE_URL"):
        OpenAICompatibleBackend()


def test_openai_backend_request_shape(monkeypatch):
    captured = {}

    class FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(req, timeout):
        captured["url"] = req.full_url
        captured["body"] = json.loads(req.data.decode("utf-8"))
        captured["auth"] = req.get_header("Authorization")
        reply = {"choices": [{"message": {"content": "  hello  "}}]}
        return FakeResp(json.dumps(reply).encode("utf-8"))

    monkeypatch.setattr(backends.urllib.request, "urlopen", fake_urlopen)
    be = OpenAICompatibleBackend("http://localhost:1234/v1/", "local-model", api_key="")
    out = be.complete("triage", "sys", "usr")
    assert out.text == "hello"
    assert captured["url"] == "http://localhost:1234/v1/chat/completions"
    assert captured["body"]["temperature"] == 0
    assert captured["body"]["messages"][0] == {"role": "system", "content": "sys"}
    assert captured["auth"] is None
    assert be.id == "openai:local-model"
