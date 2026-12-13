"""Tests for the deterministic UUIDs and the rows handed to the database. No database."""

import uuid
from datetime import date, timedelta

from data_generator.etl import ids
from data_generator.etl.adapt_billing import (
    adapt_claims,
    adapt_patients,
    billing_rows,
    read_prices,
    read_procedure_map,
)
from data_generator.etl.adapt_payout import adapt_statements, general_rules
from data_generator.etl.config import BILLING_START, HOSPITALS, SYNTHEA_PAYER_MAP
from data_generator.etl.load_billing import TABLES, table_rows

PHYSICIANS = {f"99999{i:05d}": [h["cnpj"] for h in HOSPITALS[: 1 + i % 2]] for i in range(10)}

# Foreign keys that table_rows() fills, and the table each one points to.
FOREIGN_KEYS = {
    "claim": {"related_claim_id": "claim", "patient_id": "patient"},
    "claim_item": {"claim_id": "claim", "related_item_id": "claim_item"},
    "claim_response": {"claim_id": "claim"},
    "claim_response_item": {"claim_response_id": "claim_response", "claim_item_id": "claim_item"},
    "explanation_of_benefit": {"claim_id": "claim"},
    "explanation_of_benefit_item": {
        "explanation_of_benefit_id": "explanation_of_benefit", "claim_item_id": "claim_item",
    },
    "payout_item": {
        "payout_statement_id": "payout_statement", "claim_item_id": "claim_item",
        "payout_rule_id": "payout_rule",
    },
}


def make_rows():
    payers = sorted(SYNTHEA_PAYER_MAP)
    sources = [
        {
            "source_id": f"claim-{i:04d}",
            "patient": {"source_id": f"patient-{i % 5}", "gender": "female", "birth_year": 1980},
            "physician_source_id": sorted(PHYSICIANS)[i % len(PHYSICIANS)],
            "synthea_payer": payers[i % len(payers)],
            "encounter_class": "AMB",
            "encounter_type": "185349003",
            "service_date": BILLING_START + timedelta(days=i),
            "submitted_at": BILLING_START + timedelta(days=i),
            "item_codes": ["73761001"] if i % 3 else [],
        }
        for i in range(1500)
    ]
    claims = adapt_claims(sources, PHYSICIANS, read_procedure_map(), read_prices())
    rules = general_rules(HOSPITALS)
    return table_rows(adapt_patients(sources, claims), billing_rows(claims), rules, adapt_statements(claims, rules))


def test_same_key_same_id():
    assert ids.physician_id("9999999999") == ids.physician_id("9999999999")
    assert ids.physician_id("9999999999") != ids.physician_id("9999999998")


def test_same_key_in_different_tables_gives_different_ids():
    assert ids.patient_id("abc") != ids.claim_id("abc")
    assert ids.claim_id("abc") != ids.claim_id("abc", appeal=True)


def test_ids_are_fixed():
    """Changing NAMESPACE or a key format changes every id, including the ones in tokens."""
    assert ids.hospital_id("48291736000192") == uuid.UUID("b1839d94-1986-51d3-9d45-b2a8736595e2")
    assert ids.payout_rule_id("1", None, date(2021, 1, 1)) == ids.payout_rule_id("1", "", date(2021, 1, 1))


def test_ids_unique_within_each_table():
    rows = make_rows()
    for table in TABLES:
        table_ids = [r["id"] for r in rows[table]]
        assert len(table_ids) == len(set(table_ids)), table


def test_foreign_keys_point_to_rows_in_the_load():
    rows = make_rows()
    assert rows["claim"] and any(r["related_claim_id"] for r in rows["claim"])
    for table, keys in FOREIGN_KEYS.items():
        for column, target in keys.items():
            existing = {r["id"] for r in rows[target]}
            for row in rows[table]:
                assert row[column] is None or row[column] in existing, (table, column)


def test_rows_same_input_same_ids():
    assert make_rows() == make_rows()
