"""Generate and load the whole database in one transaction: all or nothing.

The master data load truncates with CASCADE, which also wipes every table below
it, so the tables are always loaded together, by this single command:

  python -m data_generator.etl.load_all
"""

from collections import defaultdict

import psycopg

from data_generator.etl.adapt_billing import (
    adapt_claims,
    adapt_patients,
    billing_rows,
    check_billing_config,
    extract_sources,
    read_prices,
    read_procedure_map,
)
from data_generator.etl.adapt_payout import (
    adapt_statements,
    check_payout_config,
    exception_rules,
    general_rules,
)
from data_generator.etl.config import DATABASE_URL, DENIAL_REASONS, HOSPITALS, PAYERS
from data_generator.etl.load_billing import load_billing
from data_generator.etl.load_master_data import (
    adapt_physician_hospitals,
    adapt_physicians,
    check_config,
    extract_practitioners,
    load_master_data,
)

TABLES = (
    "hospital", "physician", "physician_hospital", "payer", "denial_reason", "patient",
    "claim", "claim_item", "claim_response", "claim_response_item",
    "explanation_of_benefit", "explanation_of_benefit_item",
    "payout_rule", "payout_statement", "payout_item",
)


def main() -> None:
    procedure_map, prices = read_procedure_map(), read_prices()
    check_config()
    check_billing_config(procedure_map, prices)
    check_payout_config(HOSPITALS)

    physicians = adapt_physicians(extract_practitioners())
    links = adapt_physician_hospitals(physicians, HOSPITALS)
    hospitals_of = defaultdict(list)
    for link in links:
        hospitals_of[link["source_id"]].append(link["cnpj"])

    sources = list(extract_sources())
    claims = adapt_claims(sources, hospitals_of, procedure_map, prices)
    patients = adapt_patients(sources, claims)
    general = general_rules(HOSPITALS)
    rules = general + exception_rules(links, general)
    statements = adapt_statements(claims, rules)

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.transaction():
            load_master_data(conn, HOSPITALS, physicians, links, PAYERS, DENIAL_REASONS)
            load_billing(conn, patients, billing_rows(claims), rules, statements)
        for table in TABLES:
            count = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            print(f"{table}: {count}")


if __name__ == "__main__":
    main()
