"""Load patients, guias, responses, EOBs and payout into the database.

The adapt step hands over rows keyed by natural keys (Synthea ids, CNPJ, payer
name, guia number, item sequence). table_rows() turns them into table rows with
deterministic UUIDs (see ids.py); the foreign keys then reject any id that
points nowhere. Runs inside the caller's transaction (see load_all.py) and
finishes with invariant checks: any violation raises and rolls back the whole load.
"""

import psycopg

from data_generator.etl import ids
from data_generator.etl.config import BILLING_START

TABLES = (
    "patient", "claim", "claim_item", "claim_response", "claim_response_item",
    "explanation_of_benefit", "explanation_of_benefit_item",
    "payout_rule", "payout_statement", "payout_item",
)

AMOUNTS = ("submitted_amount", "denied_amount", "recovered_amount", "paid_amount")
MEMORY = (
    "kind", "event_date", "item_amount", "approved_amount", "administrative_denied_amount",
    "technical_denied_amount", "base_amount", "calculated_amount", "previously_paid_amount", "amount",
)
PERCENTAGES = ("fee_percentage", "administrative_denial_percentage", "technical_denial_percentage")

# Each query returns the rows that break the invariant; all must come back empty.
CHECKS = {
    "guia total = sum of its items": """
        SELECT c.number FROM claim c JOIN claim_item ci ON ci.claim_id = c.id
        GROUP BY c.id HAVING c.total_amount <> sum(ci.amount)""",
    "response item: approved + denied = charged": """
        SELECT ci.id FROM claim_response_item r JOIN claim_item ci ON ci.id = r.claim_item_id
        WHERE r.approved_amount + r.denied_amount <> ci.amount""",
    "response covers every item of its guia": """
        SELECT ci.id FROM claim_item ci JOIN claim_response cr ON cr.claim_id = ci.claim_id
        LEFT JOIN claim_response_item r ON r.claim_item_id = ci.id WHERE r.id IS NULL""",
    "appeal item contests the denied amount of an item of the related guia": """
        SELECT a.id FROM claim_item a JOIN claim ac ON ac.id = a.claim_id
        JOIN claim_item o ON o.id = a.related_item_id
        JOIN claim_response_item r ON r.claim_item_id = o.id
        WHERE o.claim_id <> ac.related_claim_id OR a.amount <> r.denied_amount
        UNION ALL
        SELECT a.id FROM claim_item a JOIN claim ac ON ac.id = a.claim_id
        WHERE (ac.related_claim_id IS NULL) <> (a.related_item_id IS NULL)""",
    "appeal submitted after the response it contests": """
        SELECT a.number FROM claim a JOIN claim_response cr ON cr.claim_id = a.related_claim_id
        WHERE a.submitted_at < cr.received_at""",
    "EOB item = first response and appeal response": """
        SELECT e.claim_item_id FROM explanation_of_benefit_item e
        JOIN claim_response_item r ON r.claim_item_id = e.claim_item_id
        LEFT JOIN claim_item a ON a.related_item_id = e.claim_item_id
        LEFT JOIN claim_response_item ar ON ar.claim_item_id = a.id
        WHERE e.denied_amount <> r.denied_amount
           OR e.denial_reason_id IS DISTINCT FROM r.denial_reason_id
           OR e.recovered_amount <> coalesce(ar.approved_amount, 0)""",
    "EOB status: partial exactly while an appeal is pending": """
        SELECT e.claim_id FROM explanation_of_benefit e
        LEFT JOIN claim a ON a.related_claim_id = e.claim_id
        LEFT JOIN claim_response ar ON ar.claim_id = a.id
        WHERE (e.status = 'partial') <> (a.id IS NOT NULL AND ar.id IS NULL)""",
    "EOB totals = sum of its items": """
        SELECT e.id FROM explanation_of_benefit e
        JOIN explanation_of_benefit_item i ON i.explanation_of_benefit_id = e.id
        GROUP BY e.id
        HAVING e.submitted_amount <> sum(i.submitted_amount) OR e.denied_amount <> sum(i.denied_amount)
            OR e.recovered_amount <> sum(i.recovered_amount) OR e.paid_amount <> sum(i.paid_amount)""",
    "every responded original guia has an EOB, and only those": """
        SELECT c.number FROM claim c
        LEFT JOIN claim_response cr ON cr.claim_id = c.id
        LEFT JOIN explanation_of_benefit e ON e.claim_id = c.id
        WHERE c.related_claim_id IS NULL AND (cr.id IS NULL) <> (e.id IS NULL)""",
    "general payout rule: no gaps from BILLING_START on": """
        SELECT hospital_id FROM (
          SELECT hospital_id, valid_from, valid_to,
                 lag(valid_to) OVER w AS previous_to,
                 row_number() OVER w AS n,
                 count(*) OVER (PARTITION BY hospital_id) AS total
          FROM payout_rule WHERE physician_id IS NULL
          WINDOW w AS (PARTITION BY hospital_id ORDER BY valid_from)) r
        WHERE (n = 1 AND valid_from > %(billing_start)s)
           OR (n > 1 AND valid_from <> previous_to)
           OR (n = total AND valid_to IS NOT NULL)
        UNION ALL
        SELECT h.id FROM hospital h
        WHERE NOT EXISTS (SELECT 1 FROM payout_rule r WHERE r.hospital_id = h.id AND r.physician_id IS NULL)""",
    "payout item uses the most specific rule valid on the service date": """
        SELECT ri.id FROM payout_item ri
        JOIN claim_item ci ON ci.id = ri.claim_item_id JOIN claim c ON c.id = ci.claim_id
        JOIN LATERAL (
          SELECT r.id FROM payout_rule r
          WHERE r.hospital_id = c.hospital_id
            AND (r.physician_id = c.physician_id OR r.physician_id IS NULL)
            AND daterange(r.valid_from, r.valid_to) @> c.service_date
          ORDER BY r.physician_id NULLS LAST LIMIT 1) expected ON true
        WHERE ri.payout_rule_id <> expected.id""",
    "sum of an item's payouts = payout recalculated with the current EOB values": """
        SELECT e.claim_item_id FROM explanation_of_benefit_item e
        LEFT JOIN denial_reason d ON d.id = e.denial_reason_id
        CROSS JOIN LATERAL (
          SELECT count(*) AS n, sum(amount) AS paid, (array_agg(payout_rule_id))[1] AS rule_id
          FROM payout_item WHERE claim_item_id = e.claim_item_id) ri
        LEFT JOIN payout_rule r ON r.id = ri.rule_id
        CROSS JOIN LATERAL (SELECT e.denied_amount - e.recovered_amount AS denied) cur
        WHERE ri.n = 0
           OR ri.paid <> round(round(
                (e.submitted_amount - cur.denied)
                + cur.denied * CASE d.denial_type
                    WHEN 'administrative' THEN r.administrative_denial_percentage
                    WHEN 'technical' THEN r.technical_denial_percentage
                    ELSE 0 END / 100, 2) * r.fee_percentage / 100, 2)""",
    "payout only for items of guias with an EOB": """
        SELECT ri.id FROM payout_item ri
        LEFT JOIN explanation_of_benefit_item e ON e.claim_item_id = ri.claim_item_id
        WHERE e.id IS NULL""",
    "statement total = sum of its items, and items fall in the statement's month": """
        SELECT s.id FROM payout_statement s JOIN payout_item ri ON ri.payout_statement_id = s.id
        GROUP BY s.id
        HAVING s.total_amount <> sum(ri.amount)
            OR bool_or(date_trunc('month', ri.event_date)::date <> s.reference_month)""",
    "statement belongs to the physician and hospital of its guias": """
        SELECT ri.id FROM payout_item ri
        JOIN payout_statement s ON s.id = ri.payout_statement_id
        JOIN claim_item ci ON ci.id = ri.claim_item_id JOIN claim c ON c.id = ci.claim_id
        WHERE (s.physician_id, s.hospital_id) <> (c.physician_id, c.hospital_id)""",
}


def table_rows(
    patients: list[dict], rows: dict[str, list[dict]], rules: list[dict], statements: list[dict]
) -> dict[str, list[dict]]:
    """Rows for each table, in insert order, with ids and foreign keys resolved.

    No database access: ids come from natural keys, so this can be tested alone.
    """
    # Guia ids come from the Synthea claim id; appeals from their original's.
    source_of = {c["number"]: c["source_id"] for c in rows["claim"] if c["source_id"]}
    claim_uuid = {
        c["number"]: ids.claim_id(c["source_id"]) if c["source_id"]
        else ids.claim_id(source_of[c["related_number"]], appeal=True)
        for c in rows["claim"]
    }

    def item_uuid(number: str, sequence: int):
        return ids.child_id("claim_item", claim_uuid[number], sequence)

    out = {table: [] for table in TABLES}
    out["patient"] = [
        {"id": ids.patient_id(p["source_id"]), **p} for p in patients
    ]
    for c in rows["claim"]:
        out["claim"].append({
            "id": claim_uuid[c["number"]], "number": c["number"], "source_id": c["source_id"],
            "related_claim_id": claim_uuid[c["related_number"]] if c["related_number"] else None,
            "physician_id": ids.physician_id(c["physician_source_id"]),
            "hospital_id": ids.hospital_id(c["hospital_cnpj"]),
            "payer_id": ids.payer_id(c["payer"]),
            "patient_id": ids.patient_id(c["patient_source_id"]),
            "encounter_class": c["encounter_class"], "service_date": c["service_date"],
            "submitted_at": c["submitted_at"], "total_amount": c["total_amount"],
        })
    for i in rows["claim_item"]:
        out["claim_item"].append({
            "id": item_uuid(i["number"], i["sequence"]), "claim_id": claim_uuid[i["number"]],
            "sequence": i["sequence"], "tuss_code": i["tuss_code"], "description": i["description"],
            "kind": i["kind"], "amount": i["amount"],
            "related_item_id": item_uuid(i["related_number"], i["related_sequence"]) if i["related_number"] else None,
        })
    for r in rows["claim_response"]:
        out["claim_response"].append({
            "id": ids.child_id("claim_response", claim_uuid[r["number"]]),
            "claim_id": claim_uuid[r["number"]], "received_at": r["received_at"],
        })
    for r in rows["claim_response_item"]:
        item = item_uuid(r["number"], r["sequence"])
        out["claim_response_item"].append({
            "id": ids.child_id("claim_response_item", item),
            "claim_response_id": ids.child_id("claim_response", claim_uuid[r["number"]]),
            "claim_item_id": item, "approved_amount": r["approved_amount"],
            "denied_amount": r["denied_amount"], "denial_reason_id": ids.denial_reason_id(r["reason"]),
        })
    for e in rows["explanation_of_benefit"]:
        out["explanation_of_benefit"].append({
            "id": ids.child_id("explanation_of_benefit", claim_uuid[e["number"]]),
            "claim_id": claim_uuid[e["number"]], "status": e["status"],
            **{field: e[field] for field in AMOUNTS},
        })
    for e in rows["explanation_of_benefit_item"]:
        item = item_uuid(e["number"], e["sequence"])
        out["explanation_of_benefit_item"].append({
            "id": ids.child_id("explanation_of_benefit_item", item),
            "explanation_of_benefit_id": ids.child_id("explanation_of_benefit", claim_uuid[e["number"]]),
            "claim_item_id": item, **{field: e[field] for field in AMOUNTS},
            "denial_reason_id": ids.denial_reason_id(e["reason"]),
        })
    for r in rules:
        out["payout_rule"].append({
            "id": ids.payout_rule_id(r["hospital_cnpj"], r["physician_source_id"], r["valid_from"]),
            "hospital_id": ids.hospital_id(r["hospital_cnpj"]),
            "physician_id": ids.physician_id(r["physician_source_id"]) if r["physician_source_id"] else None,
            **{field: r[field] for field in PERCENTAGES},
            "valid_from": r["valid_from"], "valid_to": r["valid_to"],
        })
    for s in statements:
        statement = ids.payout_statement_id(s["physician_source_id"], s["hospital_cnpj"], s["reference_month"])
        out["payout_statement"].append({
            "id": statement,
            "physician_id": ids.physician_id(s["physician_source_id"]),
            "hospital_id": ids.hospital_id(s["hospital_cnpj"]),
            "reference_month": s["reference_month"], "closed_at": s["closed_at"],
            "total_amount": s["total_amount"],
        })
        for i in s["items"]:
            item = item_uuid(i["number"], i["sequence"])
            out["payout_item"].append({
                "id": ids.child_id("payout_item", item, i["event_date"]),
                "payout_statement_id": statement, "claim_item_id": item,
                "payout_rule_id": ids.payout_rule_id(*i["rule_key"]),
                **{field: i[field] for field in MEMORY},
            })
    return out


def insert(cur: psycopg.Cursor, table: str, rows: list[dict]) -> None:
    if not rows:
        return
    columns = list(rows[0])
    cur.executemany(
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(f'%({c})s' for c in columns)})",
        rows,
    )


def check_invariants(cur: psycopg.Cursor) -> None:
    failures = []
    for name, query in CHECKS.items():
        broken = cur.execute(query, {"billing_start": BILLING_START}).fetchall()
        if broken:
            failures.append(f"{name}: {len(broken)} rows, e.g. {broken[:3]}")
    if failures:
        raise RuntimeError("invariants broken:\n  " + "\n  ".join(failures))


def load_billing(
    conn: psycopg.Connection,
    patients: list[dict],
    rows: dict[str, list[dict]],
    rules: list[dict],
    statements: list[dict],
) -> None:
    """Wipe and insert everything below the master data.

    The master data TRUNCATE ... CASCADE already wipes the tables that reference
    physicians or hospitals, but not patient, which references neither; listing
    them all here keeps this load idempotent on its own.
    """
    tables = table_rows(patients, rows, rules, statements)
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(f"TRUNCATE {', '.join(TABLES)} CASCADE")
        for table in TABLES:
            insert(cur, table, tables[table])
        check_invariants(cur)
