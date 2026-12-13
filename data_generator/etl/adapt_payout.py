"""Payout rules and monthly payout statements. No database here.

Each payout item keeps its calculation memory (values, rule, base, calculated
amount, previously paid), so the assistant can explain every value without
recalculating anything. See "Ajustes de repasse por recálculo" in docs/decisoes.md.
"""

import random
from collections import defaultdict
from datetime import date
from decimal import Decimal

from data_generator.etl.adapt_billing import ZERO, money
from data_generator.etl.config import (
    BILLING_START,
    DENIAL_REASONS,
    REFERENCE_DATE,
    PAYOUT_EXCEPTION_BONUS,
    PAYOUT_EXCEPTION_MONTHS,
    PAYOUT_EXCEPTION_PROBABILITY,
    PAYOUT_RULES,
    SEED,
    STATEMENT_CLOSING_DAY,
)

PERCENT_FIELDS = ("fee_percentage", "administrative_denial_percentage", "technical_denial_percentage")


def add_months(day: date, months: int) -> date:
    """First day of the month `months` after the month of `day`."""
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


# --- rules -----------------------------------------------------------------------

def check_payout_config(hospitals: list[dict], rules: dict = PAYOUT_RULES) -> None:
    """One rule list per hospital, starting on BILLING_START, in date order."""
    errors = []
    if set(rules) != {h["name"] for h in hospitals}:
        errors.append("PAYOUT_RULES must have exactly one entry per hospital")
    for name, periods in rules.items():
        starts = [p["valid_from"] for p in periods]
        if not periods or starts[0] != BILLING_START:
            errors.append(f"{name}: the first rule must start on BILLING_START ({BILLING_START})")
        if starts != sorted(set(starts)):
            errors.append(f"{name}: rules must be in strictly increasing date order")
        for period in periods:
            if not all(0 <= period[f] <= 100 for f in PERCENT_FIELDS):
                errors.append(f"{name}: percentages must be between 0 and 100")
    if errors:
        raise ValueError("invalid payout config:\n  " + "\n  ".join(errors))


def general_rules(hospitals: list[dict]) -> list[dict]:
    """The config periods, each closed by the next one (valid_to exclusive)."""
    cnpj = {h["name"]: h["cnpj"] for h in hospitals}
    rules = []
    for name, periods in PAYOUT_RULES.items():
        for period, following in zip(periods, periods[1:] + [None]):
            rules.append({
                "hospital_cnpj": cnpj[name],
                "physician_source_id": None,
                **{f: Decimal(period[f]) for f in PERCENT_FIELDS},
                "valid_from": period["valid_from"],
                "valid_to": following["valid_from"] if following else None,
            })
    return rules


def rule_for(rules: list[dict], hospital_cnpj: str, physician_source_id: str | None, day: date) -> dict | None:
    """The rule of that level valid on `day`, if any."""
    for rule in rules:
        if (
            rule["hospital_cnpj"] == hospital_cnpj
            and rule["physician_source_id"] == physician_source_id
            and rule["valid_from"] <= day
            and (rule["valid_to"] is None or day < rule["valid_to"])
        ):
            return rule
    return None


def exception_rules(links: list[dict], general: list[dict], seed: int = SEED) -> list[dict]:
    """At most one negotiated exception per physician-hospital link.

    Drawn per link (own seed), so adding a physician changes no one else's draw.
    The exception adds points to the share of the general rule valid when it
    starts and keeps that rule's denial percentages.
    """
    months = (REFERENCE_DATE.year - BILLING_START.year) * 12 + REFERENCE_DATE.month - BILLING_START.month
    rules = []
    for link in sorted(links, key=lambda l: (l["source_id"], l["cnpj"])):
        rng = random.Random(f"{seed}:payout_exception:{link['source_id']}:{link['cnpj']}")
        if rng.random() >= PAYOUT_EXCEPTION_PROBABILITY:
            continue
        valid_from = add_months(BILLING_START, rng.randrange(1, months))
        duration = rng.choice(PAYOUT_EXCEPTION_MONTHS)
        base = rule_for(general, link["cnpj"], None, valid_from)
        rules.append({
            "hospital_cnpj": link["cnpj"],
            "physician_source_id": link["source_id"],
            "fee_percentage": min(base["fee_percentage"] + rng.choice(PAYOUT_EXCEPTION_BONUS), Decimal(100)),
            "administrative_denial_percentage": base["administrative_denial_percentage"],
            "technical_denial_percentage": base["technical_denial_percentage"],
            "valid_from": valid_from,
            "valid_to": add_months(valid_from, duration) if duration else None,
        })
    return rules


def applicable_rule(rules: list[dict], hospital_cnpj: str, physician_source_id: str, day: date) -> dict:
    """The most specific rule wins: the physician's exception, else the general rule."""
    rule = rule_for(rules, hospital_cnpj, physician_source_id, day) or rule_for(rules, hospital_cnpj, None, day)
    if rule is None:
        raise ValueError(f"no payout rule for hospital {hospital_cnpj} on {day}")
    return rule


# --- statements ------------------------------------------------------------------

def calculate(item_amount: Decimal, denied: Decimal, reason_type: str | None, rule: dict) -> dict:
    """Payout an item is worth with the current values (calculation memory)."""
    administrative = denied if reason_type == "administrative" else ZERO
    technical = denied if reason_type == "technical" else ZERO
    base = money(
        (item_amount - denied)
        + administrative * rule["administrative_denial_percentage"] / 100
        + technical * rule["technical_denial_percentage"] / 100
    )
    return {
        "item_amount": item_amount,
        "approved_amount": item_amount - denied,
        "administrative_denied_amount": administrative,
        "technical_denied_amount": technical,
        "base_amount": base,
        "calculated_amount": money(base * rule["fee_percentage"] / 100),
    }


def closing_date(month: date) -> date | None:
    """When the statement of `month` closes; None while it is still open."""
    closing = add_months(month, 1).replace(day=STATEMENT_CLOSING_DAY)
    return closing if closing <= REFERENCE_DATE else None


def rule_key(rule: dict) -> tuple:
    return (rule["hospital_cnpj"], rule["physician_source_id"], rule["valid_from"])


def adapt_statements(claims: list[dict], rules: list[dict]) -> list[dict]:
    """Monthly statements per physician and hospital, from the guia timelines.

    The first response gives the 'initial' payout of each item; an appeal
    response recalculates it and the difference, when not zero, is an
    'adjustment' in the statement of the month it happens. The rule is always
    the one valid on the service date.
    """
    reason_types = {r["tiss_code"]: r["denial_type"] for r in DENIAL_REASONS}
    lines = defaultdict(list)
    for claim in claims:
        if claim["response_date"] is None:
            continue
        rule = applicable_rule(rules, claim["hospital_cnpj"], claim["physician_source_id"], claim["service_date"])
        for item in claim["items"]:
            reason_type = reason_types.get(item["reason"])
            events = [("initial", claim["response_date"], item["denied"])]
            if claim["appeal_response_date"] and item["appealed"]:
                events.append(("adjustment", claim["appeal_response_date"], item["denied"] - item["recovered"]))
            paid = ZERO
            for kind, day, denied in events:
                memory = calculate(item["amount"], denied, reason_type, rule)
                amount = memory["calculated_amount"] - paid
                if kind == "adjustment" and amount == ZERO:
                    continue
                month = day.replace(day=1)
                lines[(claim["physician_source_id"], claim["hospital_cnpj"], month)].append({
                    "number": claim["number"], "sequence": item["sequence"],
                    "rule_key": rule_key(rule), "kind": kind, "event_date": day,
                    **memory, "previously_paid_amount": paid, "amount": amount,
                })
                paid += amount
    return [
        {
            "physician_source_id": physician, "hospital_cnpj": cnpj,
            "reference_month": month, "closed_at": closing_date(month),
            "total_amount": sum(i["amount"] for i in items), "items": items,
        }
        for (physician, cnpj, month), items in sorted(lines.items())
    ]
