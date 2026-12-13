"""Adapt Synthea claims into guias, payer responses (glosas), appeals and EOBs.

No database here: every function returns plain dicts, so it can be tested alone.

Each guia's draws use their own random.Random, seeded with the purpose and the
Synthea claim id (f"{seed}:denial:{claim_id}"). Adding, removing or reordering
claims therefore never changes the draws of the others.
"""

import csv
import json
import random
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from data_generator.etl.config import (
    APPEAL_DAYS,
    APPEAL_PROBABILITY,
    APPEAL_RESPONSE_DAYS,
    APPEAL_SUCCESS,
    BILLING_START,
    CONSULTATION_ONLY_REASONS,
    CONSULTATION_TUSS_BY_CLASS,
    DENIAL_PROFILES,
    DENIAL_REASONS,
    FHIR_DIR,
    INPATIENT_ONLY_REASONS,
    NO_CONSULTATION_ENCOUNTER_TYPES,
    PARTIAL_DENIAL_REASONS,
    PAYER_PRICE_FACTORS,
    PROCEDURE_CLASSIFICATION_CSV,
    PROCEDURE_ONLY_REASONS,
    REFERENCE_DATE,
    RESPONSE_DAYS,
    SEED,
    SEX_SPECIFIC_GROUPS,
    SEX_SPECIFIC_REASONS,
    SYNTHEA_PAYER_MAP,
    TUSS_PRICES_CSV,
)

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


# --- reference tables ----------------------------------------------------------

def read_procedure_map(path: Path = PROCEDURE_CLASSIFICATION_CSV) -> dict[str, dict]:
    """SNOMED code -> TUSS code and group, for medical procedures that have a TUSS code."""
    with open(path, newline="") as f:
        return {
            row["code"]: {"tuss_code": row["tuss_code"], "group": row["group"]}
            for row in csv.DictReader(f)
            if row["category"] == "medical_procedure" and row["tuss_code"]
        }


def read_prices(path: Path = TUSS_PRICES_CSV) -> dict[str, dict]:
    """TUSS code -> description and base price."""
    with open(path, newline="") as f:
        return {
            row["tuss_code"]: {"description": row["description"], "price": Decimal(row["price"])}
            for row in csv.DictReader(f)
        }


def check_billing_config(procedure_map: dict, prices: dict) -> None:
    """Every TUSS code we may bill has a price, and every payer has a price factor."""
    errors = []
    codes = {p["tuss_code"] for p in procedure_map.values()} | set(CONSULTATION_TUSS_BY_CLASS.values())
    if missing := codes - set(prices):
        errors.append(f"TUSS codes without price: {sorted(missing)}")
    if set(PAYER_PRICE_FACTORS) != set(DENIAL_PROFILES):
        errors.append("PAYER_PRICE_FACTORS must have exactly one entry per payer")
    if unknown := set(SYNTHEA_PAYER_MAP.values()) - set(PAYER_PRICE_FACTORS):
        errors.append(f"payers without price factor: {sorted(unknown)}")
    if errors:
        raise ValueError("invalid billing config:\n  " + "\n  ".join(errors))


# --- extract -------------------------------------------------------------------

def last_part(reference: str) -> str:
    """'urn:uuid:abc' -> 'abc'; 'Practitioner?identifier=...|123' -> '123'."""
    return reference.replace("|", ":").rsplit(":", 1)[-1]


def extract_sources(folder: Path = FHIR_DIR) -> Iterator[dict]:
    """One dict per professional/institutional Synthea claim, with what billing needs.

    Pharmacy claims are out of scope. Patient bundles are read one at a time.
    """
    for path in sorted(Path(folder).glob("*.json")):
        resources = [e["resource"] for e in json.loads(path.read_text()).get("entry", [])]
        patients = [r for r in resources if r["resourceType"] == "Patient"]
        if not patients:
            continue  # hospitalInformation / practitionerInformation
        patient = patients[0]
        encounters = {r["id"]: r for r in resources if r["resourceType"] == "Encounter"}
        for claim in resources:
            if claim["resourceType"] != "Claim":
                continue
            if claim["type"]["coding"][0]["code"] == "pharmacy":
                continue
            encounter = encounters[last_part(claim["item"][0]["encounter"][0]["reference"])]
            yield {
                "source_id": claim["id"],
                "patient": {
                    "source_id": patient["id"],
                    "gender": patient["gender"],
                    "birth_year": int(patient["birthDate"][:4]),
                },
                "physician_source_id": last_part(encounter["participant"][0]["individual"]["reference"]),
                "synthea_payer": claim["insurance"][0]["coverage"]["display"],
                "encounter_class": encounter["class"]["code"],
                "encounter_type": encounter["type"][0]["coding"][0]["code"],
                "service_date": date.fromisoformat(claim["billablePeriod"]["start"][:10]),
                "submitted_at": date.fromisoformat(claim["created"][:10]),
                "item_codes": [
                    item["productOrService"]["coding"][0]["code"] for item in claim["item"][1:]
                ],
            }


# --- adapt: guias --------------------------------------------------------------

def build_items(source: dict, payer: str, procedure_map: dict, prices: dict) -> list[dict]:
    """Consultation (by encounter class) plus the procedures that have a TUSS code.

    Items without a TUSS code (no fee, or medical procedures with no equivalent)
    are left out. Prices: base price x payer factor.
    """
    factor = PAYER_PRICE_FACTORS[payer]
    lines = []
    if source["encounter_type"] not in NO_CONSULTATION_ENCOUNTER_TYPES:
        lines.append(("consultation", CONSULTATION_TUSS_BY_CLASS[source["encounter_class"]], None))
    for code in source["item_codes"]:
        if procedure := procedure_map.get(code):
            lines.append(("procedure", procedure["tuss_code"], procedure["group"]))
    return [
        {
            "sequence": sequence,
            "kind": kind,
            "group": group,
            "tuss_code": tuss_code,
            "description": prices[tuss_code]["description"],
            "amount": money(prices[tuss_code]["price"] * factor),
        }
        for sequence, (kind, tuss_code, group) in enumerate(lines, start=1)
    ]


def draw_hospital(source_id: str, hospitals: list[str], seed: int) -> str:
    """One of the physician's hospitals (CNPJs), drawn per guia."""
    return random.Random(f"{seed}:encounter_hospital:{source_id}").choice(sorted(hospitals))


# --- adapt: denials and appeals --------------------------------------------------

def eligible_reasons(item: dict, encounter_class: str) -> list[str]:
    """Denial reasons that make sense for this item, in config order."""
    reasons = []
    for reason in DENIAL_REASONS:
        code = reason["tiss_code"]
        if code in INPATIENT_ONLY_REASONS and encounter_class != "IMP":
            continue
        if code in CONSULTATION_ONLY_REASONS and item["kind"] != "consultation":
            continue
        if code in PROCEDURE_ONLY_REASONS and item["kind"] != "procedure":
            continue
        if code in SEX_SPECIFIC_REASONS and item["group"] not in SEX_SPECIFIC_GROUPS:
            continue
        reasons.append(code)
    return reasons


def draw_denials(claim: dict, seed: int) -> None:
    """Set item["denied"] and item["reason"] following the payer's denial profile."""
    profile = DENIAL_PROFILES[claim["payer"]]
    rng = random.Random(f"{seed}:denial:{claim['source_id']}")
    for item in claim["items"]:
        item["denied"], item["reason"] = ZERO, None
        if rng.random() >= profile["denial_rate"]:
            continue
        reasons = eligible_reasons(item, claim["encounter_class"])
        weights = [profile["reason_weights"].get(code, 1) for code in reasons]
        reason = rng.choices(reasons, weights=weights)[0]
        if reason in PARTIAL_DENIAL_REASONS:
            low, high = PARTIAL_DENIAL_REASONS[reason]
            item["denied"] = money(item["amount"] * Decimal(str(rng.uniform(low, high))))
        else:
            item["denied"] = item["amount"]
        item["reason"] = reason


def days_after(rng: random.Random, start: date, bounds: tuple[int, int]) -> date:
    return start + timedelta(days=rng.randint(*bounds))


def draw_timeline(claim: dict, reason_types: dict[str, str], seed: int) -> None:
    """Response date, appeal and its outcome. Events after REFERENCE_DATE don't exist.

    Sets claim["response_date"], claim["appeal_submitted_at"],
    claim["appeal_response_date"] (None when not happened) and, per item,
    item["appealed"] and item["recovered"] (None while the appeal is pending).
    """
    rng = random.Random(f"{seed}:timeline:{claim['source_id']}")
    response = days_after(rng, claim["submitted_at"], RESPONSE_DAYS)
    appeal = days_after(rng, response, APPEAL_DAYS)
    appeal_response = days_after(rng, appeal, APPEAL_RESPONSE_DAYS)

    claim["response_date"] = response if response <= REFERENCE_DATE else None
    claim["appeal_submitted_at"] = claim["appeal_response_date"] = None
    for item in claim["items"]:
        item["appealed"], item["recovered"] = False, ZERO
        if claim["response_date"] is None or item["denied"] == ZERO:
            continue
        denial_type = reason_types[item["reason"]]
        item["appealed"] = rng.random() < APPEAL_PROBABILITY[denial_type]
        won = rng.random() < APPEAL_SUCCESS[denial_type]
        item["recovered"] = item["denied"] if (item["appealed"] and won) else ZERO

    if not any(item["appealed"] for item in claim["items"]) or appeal > REFERENCE_DATE:
        for item in claim["items"]:
            item["appealed"], item["recovered"] = False, ZERO
        return
    claim["appeal_submitted_at"] = appeal
    if appeal_response <= REFERENCE_DATE:
        claim["appeal_response_date"] = appeal_response
    else:
        for item in claim["items"]:
            if item["appealed"]:
                item["recovered"] = None  # pending


def adapt_claims(
    sources: list[dict],
    physician_hospitals: dict[str, list[str]],
    procedure_map: dict,
    prices: dict,
    seed: int = SEED,
) -> list[dict]:
    """Original guias, each with its items, denials and timeline.

    Only encounters from BILLING_START on, and only guias with at least one item.
    Guia numbers follow (service date, Synthea id), so they don't depend on input order.
    """
    reason_types = {r["tiss_code"]: r["denial_type"] for r in DENIAL_REASONS}
    claims = []
    for source in sorted(sources, key=lambda s: (s["service_date"], s["source_id"])):
        if source["service_date"] < BILLING_START:
            continue
        payer = SYNTHEA_PAYER_MAP[source["synthea_payer"]]
        items = build_items(source, payer, procedure_map, prices)
        if not items:
            continue
        claim = {
            "source_id": source["source_id"],
            "number": f"G{len(claims) + 1:07d}",
            "patient_source_id": source["patient"]["source_id"],
            "physician_source_id": source["physician_source_id"],
            "hospital_cnpj": draw_hospital(
                source["source_id"], physician_hospitals[source["physician_source_id"]], seed
            ),
            "payer": payer,
            "encounter_class": source["encounter_class"],
            "service_date": source["service_date"],
            "submitted_at": source["submitted_at"],
            "items": items,
        }
        draw_denials(claim, seed)
        draw_timeline(claim, reason_types, seed)
        claims.append(claim)
    return claims


def adapt_patients(sources: list[dict], claims: list[dict]) -> list[dict]:
    """Patients that appear in some guia, sorted by source id."""
    used = {c["patient_source_id"] for c in claims}
    patients = {s["patient"]["source_id"]: s["patient"] for s in sources}
    return [patients[source_id] for source_id in sorted(used)]


# --- rows for the database -------------------------------------------------------

def appeal_number(claim: dict) -> str:
    return "R" + claim["number"][1:]


def billing_rows(claims: list[dict]) -> dict[str, list[dict]]:
    """Flatten the guias into rows for each table, keyed by natural keys
    (guia number, item sequence); ids are resolved on load."""
    rows = {name: [] for name in (
        "claim", "claim_item", "claim_response", "claim_response_item",
        "explanation_of_benefit", "explanation_of_benefit_item",
    )}
    for claim in claims:
        common = {k: claim[k] for k in (
            "physician_source_id", "hospital_cnpj", "payer", "patient_source_id",
            "encounter_class", "service_date",
        )}
        rows["claim"].append({
            **common, "number": claim["number"], "source_id": claim["source_id"],
            "related_number": None, "submitted_at": claim["submitted_at"],
            "total_amount": sum(i["amount"] for i in claim["items"]),
        })
        for item in claim["items"]:
            rows["claim_item"].append({
                "number": claim["number"], "sequence": item["sequence"],
                "tuss_code": item["tuss_code"], "description": item["description"],
                "kind": item["kind"], "amount": item["amount"],
                "related_number": None, "related_sequence": None,
            })
        if claim["response_date"] is None:
            continue

        rows["claim_response"].append({"number": claim["number"], "received_at": claim["response_date"]})
        for item in claim["items"]:
            rows["claim_response_item"].append({
                "number": claim["number"], "sequence": item["sequence"],
                "approved_amount": item["amount"] - item["denied"],
                "denied_amount": item["denied"], "reason": item["reason"],
            })

        appealed = [i for i in claim["items"] if i["appealed"]]
        if appealed:
            number = appeal_number(claim)
            rows["claim"].append({
                **common, "number": number, "source_id": None,
                "related_number": claim["number"], "submitted_at": claim["appeal_submitted_at"],
                "total_amount": sum(i["denied"] for i in appealed),
            })
            for sequence, item in enumerate(appealed, start=1):
                rows["claim_item"].append({
                    "number": number, "sequence": sequence,
                    "tuss_code": item["tuss_code"], "description": item["description"],
                    "kind": item["kind"], "amount": item["denied"],
                    "related_number": claim["number"], "related_sequence": item["sequence"],
                })
            if claim["appeal_response_date"] is not None:
                rows["claim_response"].append({"number": number, "received_at": claim["appeal_response_date"]})
                for sequence, item in enumerate(appealed, start=1):
                    rows["claim_response_item"].append({
                        "number": number, "sequence": sequence,
                        "approved_amount": item["recovered"],
                        "denied_amount": item["denied"] - item["recovered"],
                        "reason": item["reason"] if item["recovered"] < item["denied"] else None,
                    })

        pending = claim["appeal_submitted_at"] is not None and claim["appeal_response_date"] is None
        eob_items = []
        for item in claim["items"]:
            recovered = item["recovered"] or ZERO
            eob_items.append({
                "number": claim["number"], "sequence": item["sequence"],
                "submitted_amount": item["amount"], "denied_amount": item["denied"],
                "recovered_amount": recovered,
                "paid_amount": item["amount"] - item["denied"] + recovered,
                "reason": item["reason"],
            })
        rows["explanation_of_benefit_item"] += eob_items
        rows["explanation_of_benefit"].append({
            "number": claim["number"],
            "status": "partial" if pending else "final",
            **{field: sum(i[field] for i in eob_items) for field in (
                "submitted_amount", "denied_amount", "recovered_amount", "paid_amount",
            )},
        })
    return rows
