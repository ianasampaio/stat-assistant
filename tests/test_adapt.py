"""Tests for the adapt step of the master data load. No database, no Synthea output."""

import random
import re
from collections import Counter

import pytest

from data_generator.etl.config import (
    DENIAL_PROFILES,
    DENIAL_REASONS,
    HOSPITALS,
    PAYERS,
    SYNTHEA_PAYER_MAP,
)
from data_generator.etl import load_master_data
from data_generator.etl.load_master_data import (
    adapt_physician_hospitals,
    adapt_physicians,
    check_config,
)

N_PRACTITIONERS = 278  # same size as the Synthea base


def make_practitioner(npi: str, gender: str) -> dict:
    """Minimal FHIR Practitioner, shaped like Synthea's."""
    return {
        "resourceType": "Practitioner",
        "identifier": [{"system": "http://hl7.org/fhir/sid/us-npi", "value": npi}],
        "name": [{"family": "Reilly981", "given": ["Ted955"], "prefix": ["Dr."]}],
        "gender": gender,
    }


@pytest.fixture
def practitioners() -> list[dict]:
    return [
        make_practitioner(f"99999{i:05d}", "female" if i % 2 else "male")
        for i in range(N_PRACTITIONERS)
    ]


# --- adapt_physicians --------------------------------------------------------

def test_physicians_same_seed_same_result(practitioners):
    assert adapt_physicians(practitioners, seed=42) == adapt_physicians(practitioners, seed=42)


def test_physicians_different_seed_different_result(practitioners):
    assert adapt_physicians(practitioners, seed=42) != adapt_physicians(practitioners, seed=7)


def test_physicians_reversed_input_same_result(practitioners):
    assert adapt_physicians(practitioners[::-1]) == adapt_physicians(practitioners)


def test_physicians_shuffled_input_same_result(practitioners):
    shuffled = practitioners[:]
    random.Random(1).shuffle(shuffled)
    assert adapt_physicians(shuffled) == adapt_physicians(practitioners)


def test_physicians_one_per_practitioner_keeping_source_id(practitioners):
    physicians = adapt_physicians(practitioners)
    assert sorted(p["source_id"] for p in physicians) == sorted(
        p["identifier"][0]["value"] for p in practitioners
    )


def test_physicians_unique_and_valid_crms(practitioners):
    physicians = adapt_physicians(practitioners)
    crms = [(p["crm_number"], p["crm_state"]) for p in physicians]
    assert len(set(crms)) == len(crms)
    for number, state in crms:
        assert re.fullmatch(r"[0-9]{1,8}", number)  # same rule as the schema CHECK
        assert re.fullmatch(r"[A-Z]{2}", state)


def test_physicians_names_drop_synthea_digits_and_prefix(practitioners):
    for p in adapt_physicians(practitioners):
        assert not re.search(r"[0-9]", p["name"])
        assert not p["name"].startswith("Dr.")


# --- adapt_physician_hospitals -----------------------------------------------

@pytest.fixture
def physicians(practitioners) -> list[dict]:
    return adapt_physicians(practitioners)


def test_links_same_seed_same_result(physicians):
    assert adapt_physician_hospitals(physicians, HOSPITALS, seed=42) == adapt_physician_hospitals(
        physicians, HOSPITALS, seed=42
    )


def test_links_reversed_input_same_result(physicians):
    assert adapt_physician_hospitals(physicians[::-1], HOSPITALS) == adapt_physician_hospitals(
        physicians, HOSPITALS
    )


def test_links_shuffled_input_same_result(physicians):
    shuffled = physicians[:]
    random.Random(1).shuffle(shuffled)
    assert adapt_physician_hospitals(shuffled, HOSPITALS) == adapt_physician_hospitals(
        physicians, HOSPITALS
    )


def test_links_depend_only_on_source_id(physicians):
    """A different CRM draw must not change the links (separate random stream)."""
    renamed = [{**p, "name": "Outro Nome", "crm_number": "1"} for p in physicians]
    assert adapt_physician_hospitals(renamed, HOSPITALS) == adapt_physician_hospitals(
        physicians, HOSPITALS
    )


def test_each_physician_has_one_or_two_distinct_hospitals(physicians):
    links = adapt_physician_hospitals(physicians, HOSPITALS)
    per_physician = Counter(link["source_id"] for link in links)
    assert set(per_physician) == {p["source_id"] for p in physicians}
    assert set(per_physician.values()) <= {1, 2}
    assert len({(l["source_id"], l["cnpj"]) for l in links}) == len(links)


def test_links_point_to_configured_hospitals(physicians):
    cnpjs = {h["cnpj"] for h in HOSPITALS}
    assert {link["cnpj"] for link in adapt_physician_hospitals(physicians, HOSPITALS)} <= cnpjs


# --- check_config ------------------------------------------------------------

def test_config_is_valid():
    check_config()


def test_config_rejects_unknown_payer_in_mapping(monkeypatch):
    monkeypatch.setattr(
        load_master_data,
        "SYNTHEA_PAYER_MAP",
        {**SYNTHEA_PAYER_MAP, "Medicaid": "Convênio Inexistente"},
    )
    with pytest.raises(ValueError, match="unknown payers"):
        check_config()


def test_config_rejects_unknown_denial_reason_in_profile():
    profiles = {
        **DENIAL_PROFILES,
        "Aurora Saúde": {"denial_rate": 0.1, "reason_weights": {"9999": 1}},
    }
    with pytest.raises(ValueError, match="unknown denial reasons"):
        check_config(denial_profiles=profiles)


def test_config_rejects_payer_without_profile():
    profiles = {k: v for k, v in DENIAL_PROFILES.items() if k != "Cedro Saúde"}
    with pytest.raises(ValueError, match="one entry per payer"):
        check_config(denial_profiles=profiles)


def test_config_rejects_denial_rate_out_of_range():
    profiles = {**DENIAL_PROFILES, "Sabiá Saúde": {"denial_rate": 1.5, "reason_weights": {}}}
    with pytest.raises(ValueError, match="denial_rate"):
        check_config(denial_profiles=profiles)


def test_denial_reasons_unique_and_typed():
    codes = [r["tiss_code"] for r in DENIAL_REASONS]
    assert len(set(codes)) == len(codes)
    assert {r["denial_type"] for r in DENIAL_REASONS} <= {"administrative", "technical"}


def test_payer_names_unique():
    names = [p["name"] for p in PAYERS]
    assert len(set(names)) == len(names)
