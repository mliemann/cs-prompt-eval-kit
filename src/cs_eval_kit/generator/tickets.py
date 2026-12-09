"""Deterministic synthetic support-ticket generator.

Same seed and count always give byte-identical output. Each ticket carries
ground-truth labels (category, sentiment, urgency, churn_risk) and the key
facts a good reply must mention. Nothing here comes from real customers:
accounts are fictional ("Example" in every name), people appear only as roles,
and every number is drawn from the seed.

A few templates are deliberately ambiguous (a churn threat that mentions an
invoice, a how-to about "downgrading" a user, a feature request that calls the
current version "broken"). Real queues have those, and they are what a human
reviewer is for.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta

from cs_eval_kit.generator.vocab import ACCOUNTS, CATEGORIES, FEATURES, PLAN_TIERS, PRODUCT_AREAS

DEFAULT_SEED = 20261209
DEFAULT_COUNT = 72

# Tickets open during business hours on weekdays, starting here, in id order.
START = datetime(2026, 11, 2, 8, 0)

# Seat ranges that make sense for each plan tier.
SEATS_BY_TIER = {"starter": (5, 25), "growth": (26, 120), "enterprise": (121, 600)}

# (subject, body, facts). Slots: {area} {feature} {inv} {err} {seats} {seats2} {tier}.
# `facts` names the slots a correct reply must repeat back.
TEMPLATES: dict[str, list[tuple[str, str, tuple[str, ...]]]] = {
    "billing_question": [
        ("Question about invoice {inv}",
         "Our invoice {inv} lists {seats} seats, but only {seats2} people are active in the "
         "workspace. Can you explain the charge?", ("inv",)),
        ("Charged twice this month",
         "We were charged twice for invoice {inv}. Could you check the payment and send a "
         "corrected receipt?", ("inv",)),
        ("Receipt needed for {inv}",
         "Our finance team needs a receipt for invoice {inv} before the billing close on "
         "Friday. Could you send it over?", ("inv",)),
        ("Payment page error",
         "The payment page shows error {err} when we try to update the card on invoice {inv}.",
         ("inv", "err")),
        ("Seat count on our {tier} plan",
         "We moved to the {tier} plan last month, but invoice {inv} still bills us for "
         "{seats} seats. Which number is right?", ("inv",)),
        ("VAT number missing on {inv}",
         "Invoice {inv} is missing our VAT number, so our accounts team can't book it. "
         "Can you reissue it?", ("inv",)),
        ("Annual or monthly billing?",
         "Would switching to annual billing change what we pay per seat? Our latest invoice "
         "is {inv}.", ("inv",)),
    ],
    "bug_report": [
        ("{area} fails with error {err}",
         "{area} fails with error {err} every time we open it. It started after yesterday's "
         "update.", ("area", "err")),
        ("Error {err} in {area}",
         "We get error {err} when opening {area}; the page is not loading and the tab "
         "eventually crashes.", ("area", "err")),
        ("{area} broken after refresh",
         "{area} is broken: clicking refresh shows error {err} and the data disappears. "
         "Looks like a bug.", ("area", "err")),
        ("Empty exports from {area}",
         "CSV exports from {area} have come out empty since Monday, with error {err} in the "
         "log.", ("area", "err")),
        ("{area} totals look wrong",
         "{area} shows totals that don't match our source data. Is this a known bug? Error "
         "{err} appears in the browser console.", ("area", "err")),
        ("Login loop in {area}",
         "Some of our users get stuck in a login loop in {area} and then see error {err}.",
         ("area", "err")),
        ("{area} is very slow",
         "{area} takes over a minute to load and sometimes fails with error {err}.",
         ("area", "err")),
    ],
    "how_to": [
        ("How do I set up {area}?",
         "How do I set up {area} for a new team? Looking for the steps.", ("area",)),
        ("Restricting who sees {area}",
         "How can I configure {area} so only managers see it?", ("area",)),
        ("Where are the {area} settings?",
         "Where do I find the settings for {area}? I couldn't find them in the menu.",
         ("area",)),
        ("Changing a role in {area}",
         "How do I downgrade a user from admin to viewer in {area}?", ("area",)),
        ("Weekly summary from {area}",
         "Is there a way to send a weekly summary from {area} to our managers? What are the "
         "steps?", ("area",)),
        ("Adding a second admin",
         "How can I add a second admin to {area} without giving them full access?",
         ("area",)),
        ("Connecting {area} to our warehouse",
         "We want to set up {area} with our data warehouse. Which steps do we follow?",
         ("area",)),
    ],
    "churn_risk": [
        ("Renewal coming up",
         "We are reviewing alternatives before our renewal. {area} has not been worth the "
         "price for us.", ("area",)),
        ("Budget review",
         "Budget cuts mean we may cancel or downgrade at renewal unless we see more value "
         "from {area}.", ("area",)),
        ("Comparing options",
         "Our leadership is comparing a competitor. Honestly, {area} has been a letdown and "
         "we are not sure it is worth it.", ("area",)),
        ("About invoice {inv}",
         "After invoice {inv} we plan to cancel unless {area} improves.", ("inv", "area")),
        ("Plans for next year",
         "We expect to downgrade next year because the team barely uses {area}.", ("area",)),
        ("Is {area} worth it?",
         "Our new head of operations is asking whether {area} is worth what we pay. Can "
         "someone walk us through the value before our renewal?", ("area",)),
        ("Moving to another tool",
         "Another team here moved to a competitor and we are being asked to do the same. "
         "What would we lose from {area}?", ("area",)),
    ],
    "escalation": [
        ("URGENT: {area} outage",
         "Urgent: {area} outage, our whole team is blocked. This is the third time this "
         "month. Error {err}.", ("area", "err")),
        ("Please escalate: {area} down",
         "Please escalate. {area} has been down since this morning and it is unacceptable. "
         "We need an update today.", ("area",)),
        ("Executive update needed on {area}",
         "Our executive sponsor is asking for an update on the {area} outage. This is urgent.",
         ("area",)),
        ("URGENT: data missing in {area}",
         "Urgent: half of last week's data is missing from {area} and our board report is "
         "due tomorrow.", ("area",)),
        ("Third outage this month",
         "{area} went down again during our busiest hour. This is the third time this month "
         "and it is unacceptable.", ("area",)),
        ("Need a manager on this",
         "Please escalate the {area} problem to a manager. Our customers can't log in and "
         "we have had no update for hours.", ("area",)),
    ],
    "feature_request": [
        ("Idea: {feature}",
         "Would love {feature} in {area}.", ("feature", "area")),
        ("Feature request: {feature}",
         "Feature request: could you add {feature} to {area}? Is it on the roadmap?",
         ("feature", "area")),
        ("{area} wish list",
         "We wish {area} had {feature}. It would save our admins a lot of time.",
         ("feature", "area")),
        ("Better {feature}",
         "Would love a better {feature} in {area}; the current one feels broken.",
         ("feature", "area")),
        ("Any plans for {feature}?",
         "Is {feature} for {area} on the roadmap? Several teams here have asked for it.",
         ("feature", "area")),
        ("Suggestion for {area}",
         "Small suggestion: could you add {feature} to {area}? We'd use it every week.",
         ("feature", "area")),
        ("{feature} in {area}",
         "Feature request: it would help a lot if {area} supported {feature}. Happy to share "
         "our use case.", ("feature", "area")),
    ],
}

TONE = {
    "positive": [
        "Thanks, we really like the product overall.",
        "Appreciate the help as always!",
        "Thanks for the quick replies lately.",
    ],
    "neutral": ["", "Thank you.", "Best regards from the ops team."],
    "negative": [
        "This is really frustrating.",
        "Honestly, we are disappointed.",
        "This keeps coming back and it is frustrating.",
    ],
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


def _capitalize(text: str) -> str:
    return text[:1].upper() + text[1:]


def _next_time(rng: random.Random, current: datetime) -> datetime:
    """Advance 20 minutes to 4 hours, staying within 08:00-18:00 on weekdays."""
    t = current + timedelta(minutes=rng.randint(20, 240))
    if t.hour >= 18:
        t = (t + timedelta(days=1)).replace(hour=8, minute=rng.randint(0, 59))
    while t.weekday() >= 5:  # Saturday, Sunday
        t = (t + timedelta(days=1)).replace(hour=8)
    return t


def _ticket(rng: random.Random, index: int, category: str, template: tuple,
            area: str, feature: str, opened: datetime) -> dict:
    subject_t, body_t, fact_keys = template
    tier = rng.choice(PLAN_TIERS)
    low, high = SEATS_BY_TIER[tier]
    seats = rng.randint(low, high)
    slots = {
        "area": area,
        "feature": feature,
        "inv": f"INV-{rng.randint(10000, 99999)}",
        "err": f"E-{rng.randint(100, 999)}",
        "seats": seats,
        "seats2": seats - rng.randint(2, max(3, seats // 8)),
        "tier": tier,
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
        "created_at": opened.strftime("%Y-%m-%dT%H:%M:00Z"),
        "account": rng.choice(ACCOUNTS),
        "plan_tier": tier,
        "subject": _capitalize(subject_t.format(**slots)),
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
    """Return `count` synthetic tickets, balanced across categories, in time order."""
    if count < len(CATEGORIES):
        raise ValueError(f"count must be at least {len(CATEGORIES)}")
    rng = random.Random(seed)
    categories = [CATEGORIES[i % len(CATEGORIES)] for i in range(count)]
    rng.shuffle(categories)

    # Walk each category's templates in a shuffled cycle, and never reuse the same
    # (template, area, feature) combination, so no two tickets read the same.
    cycles: dict[str, list[int]] = {c: [] for c in CATEGORIES}
    used: set[tuple] = set()
    tickets = []
    opened = START
    for i, cat in enumerate(categories):
        if not cycles[cat]:
            cycles[cat] = list(range(len(TEMPLATES[cat])))
            rng.shuffle(cycles[cat])
        t_idx = cycles[cat].pop()
        for _ in range(50):
            area, feature = rng.choice(PRODUCT_AREAS), rng.choice(FEATURES)
            key = (cat, t_idx, area, feature if cat == "feature_request" else "")
            if key not in used:
                break
        used.add(key)
        opened = _next_time(rng, opened)
        tickets.append(_ticket(rng, i, cat, TEMPLATES[cat][t_idx], area, feature, opened))
    return tickets
