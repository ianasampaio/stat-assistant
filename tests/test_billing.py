"""Tests for the billing adapt step: guias, denials, appeals and EOB rows.
No database, no Synthea output: sources are built here, shaped like extract_sources()."""

import random
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

import pytest

from data_generator.etl.adapt_billing import (
    adapt_claims,
    billing_rows,
    build_items,
    check_billing_config,
    eligible_reasons,
    read_prices,
    read_procedure_map,
)
from data_generator.etl.config import (
    BILLING_START,
    DENIAL_PROFILES,
    REFERENCE_DATE,
    SYNTHEA_PAYER_MAP,
)

PROCEDURE_MAP = read_procedure_map()
PRICES = read_prices()
COLONOSCOPY = "73761001"  # SNOMED -> TUSS 40201082
EPISIOTOMY = "85548006"  # medical procedure without TUSS code
SCREENING = "171207006"  # no fee
IUD = "65200003"  # contraception group
OUTPATIENT_PROCEDURE = "371883000"
PHYSICIANS = {f"99999{i:05d}": ["11111111000111", "22222222000122"][: 1 + i % 2] for i in range(20)}


def make_source(i: int, *, encounter_class="AMB", encounter_type="185349003", codes=(),
                payer="Aetna", day=date(2023, 5, 10), physician=None) -> dict:
    return {
        "source_id": f"claim-{i:05d}",
        "patient": {"source_id": f"patient-{i % 7}", "gender": "female", "birth_year": 1980},
        "physician_source_id": physician or sorted(PHYSICIANS)[i % len(PHYSICIANS)],
        "synthea_payer": payer,
        "encounter_class": encounter_class,
        "encounter_type": encounter_type,
        "service_date": day,
        "submitted_at": day,
        "item_codes": list(codes),
    }


@pytest.fixture
def sources() -> list[dict]:
    """2,000 claims spread over the billing window, all payers and classes."""
    rng = random.Random(0)
    payers = sorted(SYNTHEA_PAYER_MAP)
    classes = ["AMB", "AMB", "AMB", "EMER", "IMP", "HH", "VR"]
    days = (REFERENCE_DATE - BILLING_START).days
    return [
        make_source(
            i,
            encounter_class=rng.choice(classes),
            codes=rng.choice([(), (COLONOSCOPY,), (IUD, SCREENING), (EPISIOTOMY,)]),
            payer=rng.choice(payers),
            day=BILLING_START + timedelta(days=rng.randrange(days)),
        )
        for i in range(2000)
    ]


def adapt(sources, seed=42):
    return adapt_claims(sources, PHYSICIANS, PROCEDURE_MAP, PRICES, seed=seed)


# --- items -------------------------------------------------------------------

def test_consultation_code_depends_on_encounter_class():
    codes = {
        cls: build_items(make_source(0, encounter_class=cls), "Sabiá Saúde", PROCEDURE_MAP, PRICES)[0]["tuss_code"]
        for cls in ("AMB", "VR", "EMER", "IMP", "HH")
    }
    assert codes == {"AMB": "10101012", "VR": "10101012", "EMER": "10101039",
                     "IMP": "10102019", "HH": "10101020"}


def test_outpatient_procedure_bills_no_consultation():
    source = make_source(0, encounter_type=OUTPATIENT_PROCEDURE, codes=[COLONOSCOPY])
    items = build_items(source, "Sabiá Saúde", PROCEDURE_MAP, PRICES)
    assert [i["kind"] for i in items] == ["procedure"]


def test_items_without_tuss_code_are_left_out():
    source = make_source(0, codes=[SCREENING, EPISIOTOMY, COLONOSCOPY])
    items = build_items(source, "Sabiá Saúde", PROCEDURE_MAP, PRICES)
    assert [i["tuss_code"] for i in items] == ["10101012", "40201082"]
    assert [i["sequence"] for i in items] == [1, 2]


def test_price_is_base_price_times_payer_factor():
    source = make_source(0)
    sabia = build_items(source, "Sabiá Saúde", PROCEDURE_MAP, PRICES)[0]["amount"]
    cedro = build_items(source, "Cedro Saúde", PROCEDURE_MAP, PRICES)[0]["amount"]
    assert sabia == PRICES["10101012"]["price"] == Decimal("150.00")
    assert cedro == Decimal("180.00")


def test_billing_config_is_consistent():
    check_billing_config(PROCEDURE_MAP, PRICES)


def test_billing_config_rejects_missing_price():
    prices = {code: p for code, p in PRICES.items() if code != "40201082"}
    with pytest.raises(ValueError, match="without price"):
        check_billing_config(PROCEDURE_MAP, prices)


# --- guias -------------------------------------------------------------------

def test_claims_same_seed_same_result(sources):
    assert adapt(sources) == adapt(sources)


def test_claims_different_seed_different_result(sources):
    assert adapt(sources, seed=42) != adapt(sources, seed=7)


def test_claims_shuffled_input_same_result(sources):
    shuffled = sources[:]
    random.Random(1).shuffle(shuffled)
    assert adapt(shuffled) == adapt(sources)


def test_removing_a_claim_does_not_change_the_draws_of_the_others(sources):
    def draws(claims):
        return {c["source_id"]: (c["hospital_cnpj"], [i["reason"] for i in c["items"]]) for c in claims}
    full, partial = draws(adapt(sources)), draws(adapt(sources[1:]))
    assert all(full[k] == v for k, v in partial.items())


def test_claims_before_billing_start_or_without_items_are_left_out():
    old = make_source(0, day=BILLING_START - timedelta(days=1))
    empty = make_source(1, encounter_type=OUTPATIENT_PROCEDURE, codes=[SCREENING])
    kept = make_source(2)
    assert [c["source_id"] for c in adapt([old, empty, kept])] == ["claim-00002"]


def test_hospital_is_one_of_the_physician_hospitals(sources):
    for claim in adapt(sources):
        assert claim["hospital_cnpj"] in PHYSICIANS[claim["physician_source_id"]]


# --- denials -----------------------------------------------------------------

def test_self_pay_is_never_denied(sources):
    particular = [c for c in adapt(sources) if c["payer"] == "Particular"]
    assert particular and all(i["denied"] == 0 for c in particular for i in c["items"])


def test_denial_rate_follows_payer_profile(sources):
    items = Counter()
    denied = Counter()
    for claim in adapt(sources):
        for item in claim["items"]:
            items[claim["payer"]] += 1
            denied[claim["payer"]] += item["denied"] > 0
    for payer, profile in DENIAL_PROFILES.items():
        assert abs(denied[payer] / items[payer] - profile["denial_rate"]) < 0.04, payer


def test_reason_rules():
    consultation = {"kind": "consultation", "group": None}
    procedure = {"kind": "procedure", "group": "endoscopy"}
    contraception = {"kind": "procedure", "group": "contraception"}
    assert "1903" not in eligible_reasons(consultation, "AMB")
    assert "1903" in eligible_reasons(consultation, "IMP")
    assert "1823" in eligible_reasons(consultation, "AMB")
    assert "1823" not in eligible_reasons(procedure, "AMB")
    assert "1822" in eligible_reasons(procedure, "AMB")
    assert "1822" not in eligible_reasons(consultation, "AMB")
    assert "1802" not in eligible_reasons(procedure, "AMB")
    assert "1802" in eligible_reasons(contraception, "AMB")


def test_drawn_reasons_respect_the_rules(sources):
    for claim in adapt(sources):
        for item in claim["items"]:
            if item["reason"]:
                assert item["reason"] in eligible_reasons(item, claim["encounter_class"])


def test_only_1705_denies_part_of_the_item(sources):
    for claim in adapt(sources):
        for item in claim["items"]:
            if item["reason"] == "1705":
                assert 0 < item["denied"] < item["amount"]
            elif item["reason"]:
                assert item["denied"] == item["amount"]


# --- timeline ----------------------------------------------------------------

def test_no_event_after_reference_date(sources):
    for claim in adapt(sources):
        for field in ("response_date", "appeal_submitted_at", "appeal_response_date"):
            assert claim[field] is None or claim[field] <= REFERENCE_DATE


def test_events_in_order(sources):
    for claim in adapt(sources):
        if claim["appeal_submitted_at"]:
            assert claim["submitted_at"] < claim["response_date"] < claim["appeal_submitted_at"]
        if claim["appeal_response_date"]:
            assert claim["appeal_submitted_at"] < claim["appeal_response_date"]


def test_only_denied_items_are_appealed_and_recovered(sources):
    claims = adapt(sources)
    assert any(c["appeal_response_date"] for c in claims)
    for claim in claims:
        for item in claim["items"]:
            if item["appealed"]:
                assert item["denied"] > 0
                if claim["appeal_response_date"]:
                    assert item["recovered"] in (0, item["denied"])
                else:
                    assert item["recovered"] is None  # pending
            else:
                assert item["recovered"] == 0


# --- rows --------------------------------------------------------------------

def test_rows_amounts_add_up(sources):
    rows = billing_rows(adapt(sources))
    items = {(r["number"], r["sequence"]): r for r in rows["claim_item"]}
    for response in rows["claim_response_item"]:
        item = items[(response["number"], response["sequence"])]
        assert response["approved_amount"] + response["denied_amount"] == item["amount"]
        assert (response["denied_amount"] > 0) == (response["reason"] is not None)
    for eob in rows["explanation_of_benefit_item"]:
        assert eob["paid_amount"] == eob["submitted_amount"] - eob["denied_amount"] + eob["recovered_amount"]
        assert 0 <= eob["recovered_amount"] <= eob["denied_amount"] <= eob["submitted_amount"]


def test_appeal_items_point_to_denied_items(sources):
    rows = billing_rows(adapt(sources))
    responses = {(r["number"], r["sequence"]): r for r in rows["claim_response_item"]}
    appeals = [r for r in rows["claim_item"] if r["related_number"]]
    assert appeals
    for item in appeals:
        assert item["number"] == "R" + item["related_number"][1:]
        assert item["amount"] == responses[(item["related_number"], item["related_sequence"])]["denied_amount"]


def test_eob_status_partial_only_with_pending_appeal(sources):
    claims = adapt(sources)
    rows = billing_rows(claims)
    status = {r["number"]: r["status"] for r in rows["explanation_of_benefit"]}
    for claim in claims:
        if claim["response_date"] is None:
            assert claim["number"] not in status
        else:
            pending = claim["appeal_submitted_at"] is not None and claim["appeal_response_date"] is None
            assert status[claim["number"]] == ("partial" if pending else "final")
