"""Adapt and load master data: hospitals, physicians and their links, payers, denial reasons.

Three steps, each in its own function:
  extract -> read Practitioner resources from the Synthea bundles
  adapt   -> Brazilian names, fictitious CRMs, hospital links (no database needed)
  load    -> wipe and reload inside one transaction (idempotent)

Run from the repository root:
  python -m data_generator.etl.load_master_data
"""

import random

import psycopg
from faker import Faker

from data_generator.etl import ids
from data_generator.etl.config import (
    CRM_STATE,
    DATABASE_URL,
    DENIAL_PROFILES,
    DENIAL_REASONS,
    FHIR_DIR,
    HOSPITALS,
    PAYERS,
    SECOND_HOSPITAL_PROBABILITY,
    SEED,
    SYNTHEA_PAYER_MAP,
)
from data_generator.etl.extract import read_resources


# --- extract -----------------------------------------------------------------

def extract_practitioners() -> list[dict]:
    return list(read_resources(FHIR_DIR, "practitionerInformation*.json", "Practitioner"))


def npi(practitioner: dict) -> str:
    return next(
        i["value"]
        for i in practitioner["identifier"]
        if i["system"] == "http://hl7.org/fhir/sid/us-npi"
    )


# --- adapt -------------------------------------------------------------------

def check_config(
    payers: list[dict] | None = None,
    payer_map: dict[str, str] | None = None,
    denial_profiles: dict[str, dict] | None = None,
    denial_reasons: list[dict] | None = None,
) -> None:
    """Fail fast on typos between the payer, mapping, profile and reason lists.

    Arguments default to the config, read at call time (not as default values,
    which Python evaluates once at definition), so tests can either pass them
    or monkeypatch the module.
    """
    payers = PAYERS if payers is None else payers
    payer_map = SYNTHEA_PAYER_MAP if payer_map is None else payer_map
    denial_profiles = DENIAL_PROFILES if denial_profiles is None else denial_profiles
    denial_reasons = DENIAL_REASONS if denial_reasons is None else denial_reasons
    payer_names = {p["name"] for p in payers}
    reason_codes = {r["tiss_code"] for r in denial_reasons}
    errors = []
    if unknown := set(payer_map.values()) - payer_names:
        errors.append(f"SYNTHEA_PAYER_MAP points to unknown payers: {sorted(unknown)}")
    if set(denial_profiles) != payer_names:
        errors.append(f"DENIAL_PROFILES must have exactly one entry per payer: {sorted(payer_names)}")
    for payer, profile in denial_profiles.items():
        if unknown := set(profile["reason_weights"]) - reason_codes:
            errors.append(f"{payer}: unknown denial reasons {sorted(unknown)}")
        if not 0 <= profile["denial_rate"] < 1:
            errors.append(f"{payer}: denial_rate must be in [0, 1)")
    if errors:
        raise ValueError("invalid config:\n  " + "\n  ".join(errors))


def adapt_physicians(practitioners: list[dict], seed: int = SEED) -> list[dict]:
    """Replace Synthea names with Brazilian ones and assign unique fictitious CRMs.

    Sorted by NPI so the draws don't depend on the order of the input.
    Keeps the Synthea gender, so the first name matches it.
    """
    practitioners = sorted(practitioners, key=npi)

    fake = Faker("pt_BR")
    fake.seed_instance(f"{seed}:names")
    rng = random.Random(f"{seed}:crm")
    crm_numbers = rng.sample(range(10_000, 1_000_000), len(practitioners))

    physicians = []
    for practitioner, crm_number in zip(practitioners, crm_numbers):
        if practitioner.get("gender") == "female":
            first_name = fake.first_name_female()
        else:
            first_name = fake.first_name_male()
        physicians.append(
            {
                "source_id": npi(practitioner),
                "name": f"{first_name} {fake.last_name()}",
                "crm_number": str(crm_number),
                "crm_state": CRM_STATE,
            }
        )
    return physicians


def adapt_physician_hospitals(
    physicians: list[dict], hospitals: list[dict], seed: int = SEED
) -> list[dict]:
    """Draw 1 or 2 hospitals for each physician.

    Uses its own random stream, so changing another draw (e.g. CRMs) does not
    change the links. Returns natural keys (NPI, CNPJ); ids are resolved on load.
    """
    rng = random.Random(f"{seed}:physician_hospital")
    links = []
    for physician in sorted(physicians, key=lambda p: p["source_id"]):
        count = 2 if rng.random() < SECOND_HOSPITAL_PROBABILITY else 1
        for hospital in rng.sample(hospitals, count):
            links.append({"source_id": physician["source_id"], "cnpj": hospital["cnpj"]})
    return links


# --- load --------------------------------------------------------------------

def load_master_data(
    conn: psycopg.Connection,
    hospitals: list[dict],
    physicians: list[dict],
    links: list[dict],
    payers: list[dict],
    denial_reasons: list[dict],
) -> None:
    """Wipe and reload everything in one transaction: all or nothing.

    Ids are deterministic UUIDs from the natural keys (see ids.py), so they
    are the same on every run. CASCADE also wipes every table that references
    these; that is intended, since all data is generated and reloaded together.
    A link to an unknown physician or hospital gets an id that points nowhere,
    and the foreign key rejects it.
    """
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("TRUNCATE hospital, physician, payer, denial_reason CASCADE")
        cur.executemany(
            "INSERT INTO hospital (id, name, cnpj) VALUES (%(id)s, %(name)s, %(cnpj)s)",
            [{"id": ids.hospital_id(h["cnpj"]), **h} for h in hospitals],
        )
        cur.executemany(
            """
            INSERT INTO physician (id, source_id, name, crm_number, crm_state)
            VALUES (%(id)s, %(source_id)s, %(name)s, %(crm_number)s, %(crm_state)s)
            """,
            [{"id": ids.physician_id(p["source_id"]), **p} for p in physicians],
        )
        cur.executemany(
            "INSERT INTO physician_hospital (physician_id, hospital_id) VALUES (%(physician_id)s, %(hospital_id)s)",
            [
                {"physician_id": ids.physician_id(l["source_id"]), "hospital_id": ids.hospital_id(l["cnpj"])}
                for l in links
            ],
        )
        cur.executemany(
            "INSERT INTO payer (id, name, ans_code) VALUES (%(id)s, %(name)s, %(ans_code)s)",
            [{"id": ids.payer_id(p["name"]), **p} for p in payers],
        )
        cur.executemany(
            """
            INSERT INTO denial_reason (id, tiss_code, description, denial_type)
            VALUES (%(id)s, %(tiss_code)s, %(description)s, %(denial_type)s)
            """,
            [{"id": ids.denial_reason_id(r["tiss_code"]), **r} for r in denial_reasons],
        )

def main() -> None:
    check_config()
    physicians = adapt_physicians(extract_practitioners())
    links = adapt_physician_hospitals(physicians, HOSPITALS)
    with psycopg.connect(DATABASE_URL) as conn:
        load_master_data(conn, HOSPITALS, physicians, links, PAYERS, DENIAL_REASONS)
        for table in ("hospital", "physician", "physician_hospital", "payer", "denial_reason"):
            count = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            print(f"{table}: {count}")


if __name__ == "__main__":
    main()
