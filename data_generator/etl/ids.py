"""Deterministic UUIDs for every row, derived from its natural key (uuid5).

The same row gets the same id on every load, so ids can be stored outside the
database (the physician id in the access token, for instance) and survive a
reload. Never change NAMESPACE or a key format: every id would change.

The ids are not secret: anyone with this code and a natural key (an NPI, say)
can compute the id. They carry no meaning on their own, though, and the natural
keys stay out of the assistant's reach (see the source_id rule in db/schema.sql).
"""

import uuid
from datetime import date

NAMESPACE = uuid.UUID("5d0b8f6e-3c1a-4b7e-9a2f-6c4e8d1b7a30")


def make_id(table: str, *key: object) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, "/".join([table, *(str(k) for k in key)]))


def hospital_id(cnpj: str) -> uuid.UUID:
    return make_id("hospital", cnpj)


def physician_id(npi: str) -> uuid.UUID:
    return make_id("physician", npi)


def payer_id(name: str) -> uuid.UUID:
    return make_id("payer", name)


def denial_reason_id(tiss_code: str | None) -> uuid.UUID | None:
    return make_id("denial_reason", tiss_code) if tiss_code else None


def patient_id(source_id: str) -> uuid.UUID:
    return make_id("patient", source_id)


def claim_id(synthea_claim_id: str, appeal: bool = False) -> uuid.UUID:
    """The original guia, or its appeal (at most one per guia)."""
    return make_id("appeal" if appeal else "claim", synthea_claim_id)


def child_id(table: str, parent: uuid.UUID, *key: object) -> uuid.UUID:
    """Rows identified by their parent: items by sequence, responses and EOBs by claim."""
    return make_id(table, parent, *key)


def payout_rule_id(cnpj: str, npi: str | None, valid_from: date) -> uuid.UUID:
    return make_id("payout_rule", cnpj, npi or "", valid_from)


def payout_statement_id(npi: str, cnpj: str, month: date) -> uuid.UUID:
    return make_id("payout_statement", npi, cnpj, month)
