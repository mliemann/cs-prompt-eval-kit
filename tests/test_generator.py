import json
import re
from collections import Counter

import pytest

from cs_eval_kit.generator import DEFAULT_COUNT, generate_tickets
from cs_eval_kit.generator.vocab import ACCOUNTS, CATEGORIES, SENTIMENTS, URGENCIES


def _dump(tickets):
    return json.dumps(tickets, sort_keys=True)


def test_same_seed_is_byte_identical():
    assert _dump(generate_tickets(seed=7, count=60)) == _dump(generate_tickets(seed=7, count=60))


def test_default_is_stable():
    assert _dump(generate_tickets()) == _dump(generate_tickets())


def test_different_seed_differs():
    assert _dump(generate_tickets(seed=1)) != _dump(generate_tickets(seed=2))


def test_count_and_balance(tickets):
    assert len(tickets) == DEFAULT_COUNT
    counts = Counter(t["labels"]["category"] for t in tickets)
    assert set(counts) == set(CATEGORIES)
    assert max(counts.values()) - min(counts.values()) <= 1


def test_schema_and_label_values(tickets):
    ids = [t["id"] for t in tickets]
    assert len(set(ids)) == len(ids)
    for t in tickets:
        assert set(t) == {"id", "created_at", "account", "plan_tier", "subject", "body",
                          "labels", "expected_facts"}
        assert t["account"] in ACCOUNTS
        assert t["labels"]["sentiment"] in SENTIMENTS
        assert t["labels"]["urgency"] in URGENCIES
        assert isinstance(t["labels"]["churn_risk"], bool)
        assert t["expected_facts"][0] == t["id"]
        text = f"{t['subject']} {t['body']}"
        for fact in t["expected_facts"][1:]:
            assert fact.lower() in text.lower(), (t["id"], fact)


def test_every_churn_ticket_is_flagged_and_some_others_are(tickets):
    for t in tickets:
        if t["labels"]["category"] == "churn_risk":
            assert t["labels"]["churn_risk"]
    others = [t for t in tickets if t["labels"]["churn_risk"]
              and t["labels"]["category"] != "churn_risk"]
    assert others, "expected some non-churn tickets with a churn signal"


def test_accounts_are_obviously_fictional():
    assert all(" Example " in a for a in ACCOUNTS)


def test_no_contact_details_in_tickets(tickets):
    blob = _dump(tickets)
    assert not re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", blob)
    assert not re.search(r"\+?\d{1,3}[ .-]?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}", blob)


def test_count_too_small_rejected():
    with pytest.raises(ValueError):
        generate_tickets(count=3)


# --- does the data read like a real support queue? ---------------------------------------


def test_no_two_tickets_read_the_same(tickets):
    bodies = [t["body"] for t in tickets]
    assert len(set(bodies)) == len(bodies)
    first_sentences = {t["body"].split(". ")[0] for t in tickets}
    assert len(first_sentences) >= 0.9 * len(tickets)


def test_tickets_open_on_weekdays_in_business_hours_in_order(tickets):
    from datetime import datetime

    stamps = [t["created_at"] for t in tickets]
    assert stamps == sorted(stamps)
    for s in stamps:
        when = datetime.strptime(s, "%Y-%m-%dT%H:%M:00Z")
        assert when.weekday() < 5 and 8 <= when.hour < 18, s
        assert when.year == 2026


def test_seat_counts_fit_the_plan_tier(tickets):
    from cs_eval_kit.generator.tickets import SEATS_BY_TIER

    for t in tickets:
        for m in re.finditer(r"(\d+) seats", t["body"]):
            low, high = SEATS_BY_TIER[t["plan_tier"]]
            assert low <= int(m.group(1)) <= high, (t["id"], t["plan_tier"], m.group(0))
        tier_named = re.search(r"the (starter|growth|enterprise) plan", t["body"])
        if tier_named:
            assert tier_named.group(1) == t["plan_tier"]


def test_text_has_no_template_artifacts(tickets):
    for t in tickets:
        text = f"{t['subject']} {t['body']}"
        assert "{" not in text and "}" not in text, t["id"]
        assert not re.search(r"\ba [aeio]", text, re.I), (t["id"], text)  # "a user" is fine
        assert t["subject"][0].isupper(), t["subject"]
        assert "  " not in text and "lorem" not in text.lower()
