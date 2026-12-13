"""Tests for payout rules and statements. No database."""

from datetime import date
from decimal import Decimal

import pytest

from data_generator.etl.adapt_payout import (
    adapt_statements,
    add_months,
    applicable_rule,
    calculate,
    check_payout_config,
    closing_date,
    exception_rules,
    general_rules,
)
from data_generator.etl.config import BILLING_START, HOSPITALS, REFERENCE_DATE, PAYOUT_RULES

D = Decimal
CNPJ = HOSPITALS[0]["cnpj"]  # Hospital Vale do Sol: 70% until 2024, admin 100%, technical 0%
LINKS = [{"source_id": f"99999{i:05d}", "cnpj": h["cnpj"]} for i in range(300) for h in HOSPITALS[: 1 + i % 2]]


def make_claim(reason, denied, recovered=None, appeal=True, amount=D("100.00")):
    """One-item guia from Vale do Sol, responded in March 2023, appeal answered in May."""
    return {
        "number": "G0000001", "physician_source_id": "9999900000", "hospital_cnpj": CNPJ,
        "service_date": date(2023, 2, 10), "response_date": date(2023, 3, 15),
        "appeal_submitted_at": date(2023, 4, 1) if appeal else None,
        "appeal_response_date": date(2023, 5, 20) if appeal else None,
        "items": [{
            "sequence": 1, "amount": amount, "denied": denied, "reason": reason,
            "appealed": appeal and denied > 0, "recovered": recovered if recovered is not None else D("0.00"),
        }],
    }


def payout_items(claim, rules=None):
    statements = adapt_statements([claim], rules or general_rules(HOSPITALS))
    return [item for s in statements for item in s["items"]]


# --- rules -------------------------------------------------------------------

def test_payout_config_is_consistent():
    check_payout_config(HOSPITALS)


def test_payout_config_rejects_late_first_rule():
    rules = {**PAYOUT_RULES, "Hospital Vale do Sol": [{**PAYOUT_RULES["Hospital Vale do Sol"][0],
                                                         "valid_from": date(2021, 2, 1)}]}
    with pytest.raises(ValueError, match="BILLING_START"):
        check_payout_config(HOSPITALS, rules)


def test_general_rules_have_no_gaps():
    for hospital in HOSPITALS:
        rules = sorted((r for r in general_rules(HOSPITALS) if r["hospital_cnpj"] == hospital["cnpj"]),
                       key=lambda r: r["valid_from"])
        assert rules[0]["valid_from"] == BILLING_START
        assert rules[-1]["valid_to"] is None
        assert all(a["valid_to"] == b["valid_from"] for a, b in zip(rules, rules[1:]))


def test_exceptions_only_for_linked_physicians_and_one_per_link():
    exceptions = exception_rules(LINKS, general_rules(HOSPITALS))
    linked = {(l["source_id"], l["cnpj"]) for l in LINKS}
    keys = [(e["physician_source_id"], e["hospital_cnpj"]) for e in exceptions]
    assert exceptions and set(keys) <= linked and len(keys) == len(set(keys))
    for e in exceptions:
        assert BILLING_START < e["valid_from"] <= REFERENCE_DATE
        assert e["valid_to"] is None or e["valid_to"] > e["valid_from"]
        assert e["fee_percentage"] <= 100


def test_exceptions_same_seed_same_result_and_independent_per_link():
    general = general_rules(HOSPITALS)
    full = exception_rules(LINKS, general)
    assert full == exception_rules(LINKS[::-1], general)
    partial = exception_rules(LINKS[2:], general)
    assert [e for e in full if e in partial] == partial


def test_most_specific_rule_wins():
    general = general_rules(HOSPITALS)
    exception = {**general[0], "physician_source_id": "9999900000", "fee_percentage": D(80),
                 "valid_from": date(2022, 1, 1), "valid_to": date(2023, 1, 1)}
    rules = general + [exception]
    assert applicable_rule(rules, CNPJ, "9999900000", date(2022, 6, 1)) is exception
    assert applicable_rule(rules, CNPJ, "9999900000", date(2023, 1, 1))["fee_percentage"] == 70
    assert applicable_rule(rules, CNPJ, "9999900001", date(2022, 6, 1))["fee_percentage"] == 70
    assert applicable_rule(rules, CNPJ, "9999900000", date(2024, 1, 1))["fee_percentage"] == 65


# --- calculation -------------------------------------------------------------

def test_calculation_memory():
    rule = {"fee_percentage": D(70), "administrative_denial_percentage": D(50), "technical_denial_percentage": D(0)}
    memory = calculate(D("100.00"), D("40.00"), "administrative", rule)
    assert memory["approved_amount"] == D("60.00")
    assert memory["base_amount"] == D("80.00")  # 60 + 40 x 50%
    assert memory["calculated_amount"] == D("56.00")  # 80 x 70%


def test_no_denial_pays_fee_share_once():
    items = payout_items(make_claim(None, D("0.00"), appeal=False))
    assert [(i["kind"], i["amount"]) for i in items] == [("initial", D("70.00"))]


def test_recovered_administrative_denial_absorbed_by_hospital_needs_no_adjustment():
    # Vale do Sol pays 100% of administrative denials: the physician already got it all.
    items = payout_items(make_claim("1001", D("100.00"), recovered=D("100.00")))
    assert [(i["kind"], i["amount"]) for i in items] == [("initial", D("70.00"))]


def test_recovered_technical_denial_comes_as_adjustment():
    # Technical denials pay 0%: nothing at first, the fee share once recovered.
    items = payout_items(make_claim("1819", D("100.00"), recovered=D("100.00")))
    assert [(i["kind"], i["amount"]) for i in items] == [("initial", D("0.00")), ("adjustment", D("70.00"))]
    assert items[1]["previously_paid_amount"] == D("0.00")
    assert items[1]["event_date"] == date(2023, 5, 20)


def test_adjustment_goes_to_the_statement_of_its_month():
    statements = adapt_statements([make_claim("1819", D("100.00"), recovered=D("100.00"))], general_rules(HOSPITALS))
    assert [s["reference_month"] for s in statements] == [date(2023, 3, 1), date(2023, 5, 1)]


def test_lost_appeal_changes_nothing():
    items = payout_items(make_claim("1819", D("100.00"), recovered=D("0.00")))
    assert [i["kind"] for i in items] == ["initial"]


def test_sum_of_payouts_equals_recalculation_with_final_values():
    rule = general_rules(HOSPITALS)[0]
    for reason in ("1001", "1819", "1705"):
        for recovered in (D("0.00"), D("33.33")):
            claim = make_claim(reason, D("33.33"), recovered=recovered)
            final = calculate(D("100.00"), D("33.33") - recovered,
                              "technical" if reason == "1819" else "administrative", rule)
            assert sum(i["amount"] for i in payout_items(claim)) == final["calculated_amount"]


def test_guia_without_response_has_no_payout():
    claim = make_claim(None, D("0.00"), appeal=False)
    claim["response_date"] = None
    assert payout_items(claim) == []


# --- statements --------------------------------------------------------------

def test_add_months():
    assert add_months(date(2023, 11, 20), 2) == date(2024, 1, 1)


def test_month_is_open_until_its_closing_date():
    assert closing_date(date(2023, 3, 1)) == date(2023, 4, 5)
    assert closing_date(REFERENCE_DATE.replace(day=1)) is None
