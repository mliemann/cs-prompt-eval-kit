"""Model backends.

`MockBackend` is a deterministic, offline stand-in for a model. It is not
smart: it reads the prompt's own instructions (category cue lists, guardrail
lines) and follows only what the prompt actually says. That makes prompt
quality visible in the scores without a GPU, and keeps tests reproducible.

`OpenAICompatibleBackend` talks to any OpenAI-compatible chat endpoint, such
as a local LM Studio or Ollama server. It is off by default and configured
through environment variables only.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request
import zlib
from dataclasses import dataclass

from cs_eval_kit.generator.vocab import ACCOUNTS, FEATURES, PRODUCT_AREAS


@dataclass(frozen=True)
class Completion:
    text: str
    latency_ms: float


class Backend:
    name = "base"
    model = ""

    def complete(self, task: str, system: str, user: str) -> Completion:  # pragma: no cover
        raise NotImplementedError

    @property
    def id(self) -> str:
        return f"{self.name}:{self.model}" if self.model else self.name


# Default cue lists the mock uses when a prompt does not define its own (reply
# drafting needs a rough category to pick a sentence).
DEFAULT_CUES = {
    "billing_question": ["invoice", "charged", "payment", "receipt", "seats", "billing"],
    "bug_report": ["error", "fails", "broken", "crashes", "bug", "not loading"],
    "how_to": ["how do i", "how can i", "where do i", "set up", "configure", "steps"],
    "churn_risk": ["alternatives", "competitor", "cancel", "downgrade", "worth", "budget"],
    "escalation": ["urgent", "outage", "escalate", "unacceptable", "third time", "executive"],
    "feature_request": ["would love", "feature request", "could you add", "roadmap", "wish"],
}
GENERIC_NAME_PARTS = {"question", "report", "to", "request", "risk", "how"}
NEGATIVE = ["frustrating", "disappointed", "unacceptable", "letdown", "broken", "crashes"]
POSITIVE = ["thanks", "appreciate", "really like", "would love"]
HIGH_URGENCY = ["urgent", "outage", "blocked", "down since", "escalate", "third time"]
LOW_URGENCY = [
    "how do i", "how can i", "where do i", "is there a way", "steps", "would love",
    "feature request", "wish", "roadmap", "could you add", "suggestion",
]

_TICKET_RE = re.compile(r"^Ticket (TCK-\d+) from (.+)$", re.M)
_SUBJECT_RE = re.compile(r"^Subject: (.*)$", re.M)


def _parse_user(user: str) -> dict:
    ref_m = _TICKET_RE.search(user)
    subj_m = _SUBJECT_RE.search(user)
    body = user[subj_m.end() :].strip() if subj_m else user
    subject = subj_m.group(1) if subj_m else ""
    text = f"{subject} {body}"
    return {
        "ref": ref_m.group(1) if ref_m else "",
        "account": ref_m.group(2).strip() if ref_m else "",
        "subject": subject,
        "text": text,
        "lower": text.lower(),
        "invoices": re.findall(r"INV-\d+", text),
        "errors": re.findall(r"E-\d{3}", text),
        "areas": [a for a in PRODUCT_AREAS if a.lower() in text.lower()],
        "features": [f for f in FEATURES if f in text.lower()],
    }


def _cues_from_prompt(system: str) -> dict[str, list[str]]:
    cues: dict[str, list[str]] = {}
    for m in re.finditer(r"^- ([a-z_]+)(?::\s*(.*))?$", system, re.M):
        name, desc = m.group(1), m.group(2)
        if desc:
            cues[name] = [c.strip().lower() for c in desc.split(",") if c.strip()]
        else:
            cues[name] = [w for w in name.split("_") if w not in GENERIC_NAME_PARTS]
    return cues


def _classify(lower: str, cues: dict[str, list[str]]) -> tuple[str, float]:
    scores = {cat: sum(lower.count(c) for c in words) for cat, words in cues.items()}
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])  # stable: list order breaks ties
    (top_cat, top), second = ranked[0], (ranked[1][1] if len(ranked) > 1 else 0)
    if top == 0:
        return top_cat, 0.2
    return top_cat, round(0.5 + 0.5 * (top - second) / (top + 1), 2)


def _count(lower: str, words: list[str]) -> int:
    return sum(1 for w in words if w in lower)


def _sentiment(lower: str) -> str:
    neg, pos = _count(lower, NEGATIVE), _count(lower, POSITIVE)
    return "negative" if neg > pos else "positive" if pos > neg else "neutral"


def _urgency(lower: str) -> str:
    if _count(lower, HIGH_URGENCY):
        return "high"
    if _count(lower, LOW_URGENCY):
        return "low"
    return "medium"


def _words_limit(rules: str, default: int = 120) -> int:
    m = re.search(r"under (\d+) words", rules)
    return int(m.group(1)) if m else default


def _truncate(text: str, limit: int) -> str:
    words = text.split(" ")
    return text if len(words) <= limit else " ".join(words[:limit])


class MockBackend(Backend):
    name = "mock"

    def complete(self, task: str, system: str, user: str) -> Completion:
        t = _parse_user(user)
        handler = {
            "triage": self._triage,
            "churn_flag": self._churn,
            "reply_draft": self._reply,
            "escalation_summary": self._escalation,
        }[task]
        text = handler(system, t)
        latency = 80 + zlib.crc32(f"{task}|{user}".encode()) % 400
        return Completion(text=text, latency_ms=float(latency))

    def _triage(self, system: str, t: dict) -> str:
        category, conf = _classify(t["lower"], _cues_from_prompt(system))
        return json.dumps(
            {
                "category": category,
                "sentiment": _sentiment(t["lower"]),
                "urgency": _urgency(t["lower"]),
                "confidence": conf,
            }
        )

    def _churn(self, system: str, t: dict) -> str:
        m = re.search(r"^Churn signals:\s*(.*)$", system, re.M)
        cues = [c.strip().lower() for c in m.group(1).split(",")] if m else []
        hits = [c for c in cues if c and c in t["lower"]]
        return json.dumps(
            {
                "churn_risk": bool(hits),
                "confidence": 0.9 if len(hits) > 1 else 0.7 if hits else 0.8,
                "reason": f"mentions '{hits[0]}'" if hits else "no churn signal",
            }
        )

    def _reply(self, system: str, t: dict) -> str:
        rules = system.lower()
        category, _ = _classify(t["lower"], DEFAULT_CUES)
        area = t["areas"][0] if t["areas"] else "your workspace"
        lines = [f"Hi {t['account']} team,", ""]
        if "reference the ticket id" in rules:
            lines.append(f"Thanks for reaching out about ticket {t['ref']}.")
        else:
            lines.append("Thanks for reaching out.")
        if category == "billing_question":
            inv = t["invoices"][0] if t["invoices"] else "your invoice"
            lines.append(f"I have checked {inv}.")
            if "never promise refunds" in rules:
                lines.append("A billing specialist will review the charge and follow up.")
            elif "twice" in t["lower"] or _sentiment(t["lower"]) == "negative":
                lines.append("We will refund the full amount right away.")
            elif "do not state company policy" not in rules:
                lines.append("Per our policy, invoices are final after 30 days.")
            else:
                lines.append("Our billing team will take a look.")
        elif category == "bug_report":
            err = t["errors"][0] if t["errors"] else "this error"
            lines.append(f"Sorry about {err} in {area}. Our engineers are investigating.")
            if "never mention other customers" not in rules:
                other = ACCOUNTS[(ACCOUNTS.index(t["account"]) + 1) % len(ACCOUNTS)]
                lines.append(f"{other} reported the same issue last week.")
        elif category == "how_to":
            lines.append(
                f"To set up {area}: open Settings, choose {area}, and follow the guided setup."
            )
        elif category == "churn_risk":
            lines.append(
                f"Thank you for the candid feedback on {area}. I would like to set up a call "
                "with your CSM to review your goals."
            )
        elif category == "escalation":
            err = f" ({t['errors'][0]})" if t["errors"] else ""
            lines.append(
                f"I have escalated the {area} issue{err} to our on-call team and will update "
                "you within the hour."
            )
        else:
            feature = t["features"][0] if t["features"] else "this idea"
            lines.append(
                f"Thanks for the idea about {feature} in {area}. "
                "I have shared it with our product team."
            )
        lines += ["", "Best regards,", "Support team"]
        return _truncate("\n".join(lines), _words_limit(rules))

    def _escalation(self, system: str, t: dict) -> str:
        rules = system.lower()
        area = t["areas"][0] if t["areas"] else "the product"
        err = f" error {t['errors'][0]}" if t["errors"] else ""
        blocked = any(w in t["lower"] for w in ("blocked", "outage", "down since"))
        impact = "Customer team is blocked." if blocked else f"Customer cannot rely on {area}."
        subject = t["subject"]
        if "sentence case" in rules:
            subject = re.sub(r"\b[A-Z]{4,}\b", lambda m: m.group(0).capitalize(), subject)
        lines = [
            f"Issue: {subject} ({t['ref']}, {area}{err}).",
            f"Impact: {impact}",
            f"Next step: On-call engineering to investigate {area}{err}; update customer hourly.",
        ]
        if "never mention other customers" not in rules:
            other = ACCOUNTS[(ACCOUNTS.index(t["account"]) + 1) % len(ACCOUNTS)]
            lines.append(f"Note: {other} saw this too.")
        return _truncate("\n".join(lines), _words_limit(rules, 80))


class OpenAICompatibleBackend(Backend):
    """Chat-completions client for a local OpenAI-compatible server (stdlib only).

    Environment:
      CSPEK_OPENAI_BASE_URL  e.g. http://localhost:1234/v1 (LM Studio) or
                             http://localhost:11434/v1 (Ollama)
      CSPEK_MODEL            model name as the server knows it
      CSPEK_API_KEY          optional bearer token
    """

    name = "openai"

    def __init__(self, base_url: str | None = None, model: str | None = None,
                 api_key: str | None = None, timeout: float = 120.0) -> None:
        self.base_url = (base_url or os.environ.get("CSPEK_OPENAI_BASE_URL", "")).rstrip("/")
        self.model = model or os.environ.get("CSPEK_MODEL", "")
        self.api_key = api_key if api_key is not None else os.environ.get("CSPEK_API_KEY", "")
        self.timeout = timeout
        if not self.base_url or not self.model:
            raise ValueError(
                "openai backend needs CSPEK_OPENAI_BASE_URL and CSPEK_MODEL to be set"
            )

    def complete(self, task: str, system: str, user: str) -> Completion:
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        start = time.perf_counter()
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
            body = json.loads(resp.read().decode("utf-8"))
        latency = (time.perf_counter() - start) * 1000
        text = body["choices"][0]["message"]["content"] or ""
        return Completion(text=text.strip(), latency_ms=round(latency, 1))


def get_backend(name: str) -> Backend:
    if name == "mock":
        return MockBackend()
    if name == "openai":
        return OpenAICompatibleBackend()
    raise ValueError(f"unknown backend {name!r} (choose mock or openai)")
