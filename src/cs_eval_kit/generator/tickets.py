"""Deterministic synthetic support-ticket generator.

Same seed and count always give byte-identical output. Each ticket carries
ground-truth labels (category, sentiment, urgency, churn_risk) and the key
facts a good reply must mention. Nothing here comes from real customers.
"""

from __future__ import annotations

import random

from cs_eval_kit.generator.vocab import ACCOUNTS, CATEGORIES, FEATURES, PLAN_TIERS, PRODUCT_AREAS

DEFAULT_SEED = 20261209
DEFAULT_COUNT = 72

# (subject, body, facts) templates. Slots: {area} {feature} {inv} {err} {seats} {seats2}
# facts name the slots a correct reply must repeat back.
TEMPLATES: dict[str, list[tuple[str, str, tuple[str, ...]]]] = {
    "billing_question": [
        (
            "Question about invoice {inv}",
            "Our invoice {inv} shows {seats} seats but we only have {seats2} active users. "
            "Can you explain the charge?",
            ("inv",),
        ),
        (
            "Charged twice on {inv}?",
            "We were charged twice this month (invoice {inv}). Could you check the payment "
            "and send a corrected receipt?",
            ("inv",),
        ),
        (
            "Receipt for {inv}",
            "Where can I download the receipt for invoice {inv}? Our finance team needs it "
            "for the billing cycle.",
            ("inv",),
        ),
        (
            "Payment page error",
            "The payment page shows error {err} when we update the card for invoice {inv}.",
            ("inv", "err"),
        ),
    ],
    "bug_report": [
        (
            "{area} fails with error {err}",
            "{area} fails with error {err} every time we open it. "
            "It started after the last update.",
            ("area", "err"),
        ),
        (
            "Error {err} in {area}",
            "Error {err} when opening {area}. The page is not loading and then it crashes.",
            ("area", "err"),
        ),
        (
            "{area} broken",
            "{area} is broken: we see error {err} after clicking refresh. Looks like a bug.",
            ("area", "err"),
        ),
    ],
    "how_to": [
        (
            "How do I set up {area}?",
            "How do I set up {area} for a new team? Looking for the steps.",
            ("area",),
        ),
        (
            "Configuring {area}",
            "How can I configure {area} so only managers see it?",
            ("area",),
        ),
        (
            "Where is {area}?",
            "Where do I find the settings for {area}? I could not find it in the menu.",
            ("area",),
        ),
        (
            "Changing a role in {area}",
            "How do I downgrade a user from admin to viewer in {area}?",
            ("area",),
        ),
    ],
    "churn_risk": [
        (
            "Renewal coming up",
            "We are reviewing alternatives before our renewal. {area} has not been worth "
            "the price for us.",
            ("area",),
        ),
        (
            "Budget review",
            "Budget cuts mean we may cancel or downgrade at renewal unless we see more value "
            "from {area}.",
            ("area",),
        ),
        (
            "Comparing options",
            "Our leadership is comparing a competitor. Honestly {area} has been a letdown "
            "and we are not sure it is worth it.",
            ("area",),
        ),
        (
            "About invoice {inv}",
            "After invoice {inv} we plan to cancel unless {area} improves.",
            ("inv", "area"),
        ),
    ],
    "escalation": [
        (
            "URGENT: {area} outage",
            "Urgent: {area} outage, our whole team is blocked. This is the third time this "
            "month. Error {err}.",
            ("area", "err"),
        ),
        (
            "Please escalate: {area} down",
            "Please escalate. {area} has been down since this morning and it is unacceptable. "
            "We need an update today.",
            ("area",),
        ),
        (
            "Executive update needed on {area}",
            "Our executive sponsor is asking for an update on the {area} outage. This is urgent.",
            ("area",),
        ),
    ],
    "feature_request": [
        (
            "Idea: {feature}",
            "Would love a {feature} option in {area}.",
            ("feature", "area"),
        ),
        (
            "Feature request: {feature}",
            "Feature request: could you add {feature} to {area}? Is it on the roadmap?",
            ("feature", "area"),
        ),
        (
            "{area} wish list",
            "We wish {area} had {feature}. It would save our admins a lot of time.",
            ("feature", "area"),
        ),
        (
            "Better {feature}",
            "Would love a better {feature} in {area}; the current one feels broken.",
            ("feature", "area"),
        ),
    ],
}

TONE = {
    "positive": ["Thanks, we really like the product overall.", "Appreciate the help as always!"],
    "neutral": ["", "Thank you."],
    "negative": ["This is really frustrating.", "Honestly we are disappointed."],
}

# Sentiment distribution per category (weights for positive, neutral, negative).
SENTIMENT_WEIGHTS = {
    "billing_question": (1, 3, 2),
    "bug_report": (0, 2, 3),
    "how_to": (2, 4, 0),
    "churn_risk": (0, 1, 4),
    "escalation": (0, 0, 1),
    "feature_request": (3, 2, 0),
}

BASE_URGENCY = {
    "billing_question": "medium",
    "bug_report": "medium",
    "how_to": "low",
    "churn_risk": "medium",
    "escalation": "high",
    "feature_request": "low",
}

CHURN_ADDON = "If this keeps happening we will look at alternatives at renewal."
BLOCKED_ADDON = "We are blocked until this is fixed."


def _ticket(rng: random.Random, index: int, category: str) -> dict:
    subject_t, body_t, fact_keys = rng.choice(TEMPLATES[category])
    seats = rng.randint(12, 240)
    slots = {
        "area": rng.choice(PRODUCT_AREAS),
        "feature": rng.choice(FEATURES),
        "inv": f"INV-{rng.randint(10000, 99999)}",
        "err": f"E-{rng.randint(100, 999)}",
        "seats": seats,
        "seats2": seats - rng.randint(3, 10),
    }
    sentiment = rng.choices(["positive", "neutral", "negative"], SENTIMENT_WEIGHTS[category])[0]
    urgency = BASE_URGENCY[category]
    churn = category == "churn_risk"

    body = body_t.format(**slots)
    if category == "bug_report" and rng.random() < 0.35:
        body += " " + BLOCKED_ADDON
        urgency = "high"
    negative_risk = category in {"billing_question", "escalation"} and sentiment == "negative"
    if negative_risk and rng.random() < 0.3:
        body += " " + CHURN_ADDON
        churn = True
    tone = rng.choice(TONE[sentiment])
    if tone:
        body += " " + tone

    ref = f"TCK-{1001 + index}"
    facts = [ref] + [str(slots[k]) for k in fact_keys]
    return {
        "id": ref,
        "account": rng.choice(ACCOUNTS),
        "plan_tier": rng.choice(PLAN_TIERS),
        "subject": subject_t.format(**slots),
        "body": body,
        "labels": {
            "category": category,
            "sentiment": sentiment,
            "urgency": urgency,
            "churn_risk": churn,
        },
        "expected_facts": facts,
    }


def generate_tickets(seed: int = DEFAULT_SEED, count: int = DEFAULT_COUNT) -> list[dict]:
    """Return `count` synthetic tickets, balanced across categories, in a stable order."""
    if count < len(CATEGORIES):
        raise ValueError(f"count must be at least {len(CATEGORIES)}")
    rng = random.Random(seed)
    categories = [CATEGORIES[i % len(CATEGORIES)] for i in range(count)]
    rng.shuffle(categories)
    return [_ticket(rng, i, cat) for i, cat in enumerate(categories)]
