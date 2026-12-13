"""Settings for the adaptation and load scripts."""

import os
from datetime import date
from decimal import Decimal
from pathlib import Path

# Single seed for every random draw in our scripts (Synthea has its own, in synthea/generate.sh).
SEED = 42

REPO_ROOT = Path(__file__).resolve().parents[2]
FHIR_DIR = REPO_ROOT / "output" / "fhir"

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://app:app@localhost:5432/stat_assistant"
)

# Fictitious CRMs are all issued in this state.
CRM_STATE = "SP"

# Fictitious hospitals. CNPJs have valid check digits but belong to no one we know of.
HOSPITALS = [
    {"name": "Hospital Vale do Sol", "cnpj": "48291736000192"},
    {"name": "Hospital Monte Claro", "cnpj": "73154962000179"},
    {"name": "Hospital Nova Esperança", "cnpj": "26837419000196"},
]

# Each physician works at 1 or 2 hospitals; chance of getting a second one.
SECOND_HOSPITAL_PROBABILITY = 0.5

# Fictitious payers (convênios). ANS codes in the 9000xx range, unused by real operators
# as far as we know. "Particular" is self-pay: no ANS code and no denials.
PAYERS = [
    {"name": "Aurora Saúde", "ans_code": "900001"},
    {"name": "Ipê Saúde", "ans_code": "900002"},
    {"name": "Sabiá Saúde", "ans_code": "900003"},
    {"name": "Jatobá Saúde", "ans_code": "900004"},
    {"name": "Cedro Saúde", "ans_code": "900005"},
    {"name": "Particular", "ans_code": None},
]

# Synthea payer (EOB.insurer.display) -> our payer name. Fixed mapping, no draw.
SYNTHEA_PAYER_MAP = {
    "Medicaid": "Aurora Saúde",
    "Dual Eligible": "Aurora Saúde",
    "Medicare": "Ipê Saúde",
    "Humana": "Sabiá Saúde",
    "Anthem": "Sabiá Saúde",
    "Aetna": "Jatobá Saúde",
    "Cigna Health": "Jatobá Saúde",
    "UnitedHealthcare": "Cedro Saúde",
    "Blue Cross Blue Shield": "Cedro Saúde",
    "NO_INSURANCE": "Particular",
}

# TISS table 38 (active codes, checked against the ANS API on 2026-12-06).
DENIAL_REASONS = [
    {"tiss_code": "1001", "denial_type": "administrative",
     "description": "NÚMERO DA CARTEIRA INVÁLIDO"},
    {"tiss_code": "1006", "denial_type": "administrative",
     "description": "ATENDIMENTO APÓS O DESLIGAMENTO DO BENEFICIÁRIO"},
    {"tiss_code": "1818", "denial_type": "administrative",
     "description": "COBRANÇA DE PROCEDIMENTO QUE EXIGE AUTORIZAÇÃO PRÉVIA"},
    {"tiss_code": "1321", "denial_type": "administrative",
     "description": "VALIDADE DA GUIA EXPIRADA"},
    {"tiss_code": "1308", "denial_type": "administrative",
     "description": "GUIA JÁ APRESENTADA"},
    {"tiss_code": "1323", "denial_type": "administrative",
     "description": "DATA PREENCHIDA INCORRETAMENTE"},
    {"tiss_code": "1801", "denial_type": "administrative",
     "description": "PROCEDIMENTO INVÁLIDO"},
    {"tiss_code": "1705", "denial_type": "administrative",
     "description": "VALOR APRESENTADO A MAIOR"},
    {"tiss_code": "1822", "denial_type": "administrative",
     "description": "COBRANÇA DE PROCEDIMENTO COM AUSÊNCIA DE RESULTADO OU LAUDO TÉCNICO"},
    {"tiss_code": "1802", "denial_type": "administrative",
     "description": "PROCEDIMENTO INCOMPATÍVEL COM O SEXO DO BENEFICIÁRIO"},
    {"tiss_code": "1803", "denial_type": "administrative",
     "description": "IDADE DO BENEFICIÁRIO INCOMPATÍVEL COM O PROCEDIMENTO"},
    {"tiss_code": "1819", "denial_type": "technical",
     "description": "COBRANÇA DE PROCEDIMENTO COM HISTÓRIA CLÍNICA/HIPÓTESE DIAGNÓSTICA NÃO COMPATÍVEL"},
    {"tiss_code": "1426", "denial_type": "technical",
     "description": "NÃO AUTORIZADO PELA AUDITORIA"},
    {"tiss_code": "1823", "denial_type": "technical",
     "description": "PROCEDIMENTO REALIZADO PELO MESMO PROFISSIONAL, NA MESMA ESPECIALIDADE, EM PRAZO INFERIOR AO ESTIPULADO SEM JUSTIFICATIVA"},
    {"tiss_code": "1903", "denial_type": "technical",
     "description": "PERMANÊNCIA HOSPITALAR INCOMPATÍVEL COM A EVOLUÇÃO CLÍNICA"},
]

# Denial profile per payer: share of items denied and extra weight for some reasons
# (reasons not listed weigh 1). Generation parameters only: never loaded into the
# database, so the assistant has to find these patterns in the data.
DENIAL_PROFILES = {
    "Aurora Saúde": {"denial_rate": 0.12, "reason_weights": {"1001": 5, "1006": 5, "1818": 4}},
    "Ipê Saúde": {"denial_rate": 0.08, "reason_weights": {"1819": 5, "1426": 5, "1903": 4}},
    "Sabiá Saúde": {"denial_rate": 0.05, "reason_weights": {}},
    "Jatobá Saúde": {"denial_rate": 0.10, "reason_weights": {"1705": 5, "1801": 4, "1308": 4}},
    "Cedro Saúde": {"denial_rate": 0.03, "reason_weights": {"1822": 5, "1323": 4}},
    "Particular": {"denial_rate": 0.0, "reason_weights": {}},
}

# Consultation TUSS code (table 22) by Encounter.class: the place decides the code,
# not the encounter type. Checked against the ANS API on 2026-12-06.
# VR (telemedicine) has no code of its own; teleconsultations use the regular one.
CONSULTATION_TUSS_BY_CLASS = {
    "AMB": "10101012",  # Consulta em consultório (no horário normal ou preestabelecido)
    "VR": "10101012",
    "EMER": "10101039",  # Consulta em pronto socorro
    "IMP": "10102019",  # Visita hospitalar (paciente internado)
    "HH": "10101020",  # Consulta em domicílio
}

# Encounter types (SNOMED) that bill no consultation: the fee comes from the procedure.
NO_CONSULTATION_ENCOUNTER_TYPES = {
    "371883000",  # Outpatient procedure
}

# Which SNOMED item codes are medical procedures (physician fee) or carry no fee.
PROCEDURE_CLASSIFICATION_CSV = Path(__file__).resolve().parent / "data" / "snomed_procedure_classification.csv"

# --- billing (guias, glosas, recursos) -----------------------------------------

# Only encounters from BILLING_START on become guias: older ones predate the payers
# and would stretch one price table over decades. REFERENCE_DATE is "today" for the
# data, the same end date given to Synthea (-e in synthea/generate.sh): events
# dated after it have not happened yet (no response, pending appeal).
BILLING_START = date(2021, 1, 1)
REFERENCE_DATE = date(2026, 11, 28)

# Fictitious base fee (BRL) per TUSS code, and a multiplier per payer: each payer
# pays a different amount for the same procedure. The multipliers stay in the config
# only, like the denial profiles.
TUSS_PRICES_CSV = Path(__file__).resolve().parent / "data" / "tuss_prices.csv"
PAYER_PRICE_FACTORS = {
    "Aurora Saúde": Decimal("0.85"),
    "Ipê Saúde": Decimal("0.90"),
    "Sabiá Saúde": Decimal("1.00"),
    "Jatobá Saúde": Decimal("1.10"),
    "Cedro Saúde": Decimal("1.20"),
    "Particular": Decimal("1.50"),
}

# Days between events, drawn uniformly (inclusive).
RESPONSE_DAYS = (20, 45)  # guia submitted -> payer response
APPEAL_DAYS = (5, 30)  # response -> appeal submitted
APPEAL_RESPONSE_DAYS = (20, 60)  # appeal submitted -> payer response

# Chance that a denied item is appealed, and that the appeal recovers it, by denial type.
APPEAL_PROBABILITY = {"administrative": 0.7, "technical": 0.5}
APPEAL_SUCCESS = {"administrative": 0.75, "technical": 0.35}

# 1705 (amount above the agreed price) denies only part of the item.
PARTIAL_DENIAL_REASONS = {"1705": (0.10, 0.40)}

# Denial reasons that only make sense on some items (see adapt_billing.eligible_reasons).
INPATIENT_ONLY_REASONS = {"1903"}  # length of stay
CONSULTATION_ONLY_REASONS = {"1823"}  # same professional, too soon
PROCEDURE_ONLY_REASONS = {"1822"}  # missing report
SEX_SPECIFIC_REASONS = {"1802"}  # only on sex-specific procedures
SEX_SPECIFIC_GROUPS = {"obstetric", "contraception"}

# --- payout -------------------------------------------------------------------

# General rule of each hospital over time: the physician's share of the amount, and
# how much of each denial type the physician still receives (100 = the hospital
# absorbs the denial, 0 = the physician absorbs it). A rule is valid until the next
# one starts; the first must start on BILLING_START, so there are no gaps.
PAYOUT_RULES = {
    "Hospital Vale do Sol": [
        {"valid_from": date(2021, 1, 1), "fee_percentage": 70,
         "administrative_denial_percentage": 100, "technical_denial_percentage": 0},
        {"valid_from": date(2024, 1, 1), "fee_percentage": 65,
         "administrative_denial_percentage": 100, "technical_denial_percentage": 0},
    ],
    "Hospital Monte Claro": [
        {"valid_from": date(2021, 1, 1), "fee_percentage": 75,
         "administrative_denial_percentage": 50, "technical_denial_percentage": 0},
        {"valid_from": date(2023, 7, 1), "fee_percentage": 75,
         "administrative_denial_percentage": 100, "technical_denial_percentage": 50},
    ],
    "Hospital Nova Esperança": [
        {"valid_from": date(2021, 1, 1), "fee_percentage": 60,
         "administrative_denial_percentage": 100, "technical_denial_percentage": 100},
        {"valid_from": date(2025, 1, 1), "fee_percentage": 70,
         "administrative_denial_percentage": 100, "technical_denial_percentage": 0},
    ],
}

# Negotiated exceptions: chance per physician-hospital link, extra share (points over
# the general rule), and how long they last (None = still valid).
PAYOUT_EXCEPTION_PROBABILITY = 0.15
PAYOUT_EXCEPTION_BONUS = (5, 10)
PAYOUT_EXCEPTION_MONTHS = (6, 12, 24, None)

# A month's payout statement closes on this day of the following month.
STATEMENT_CLOSING_DAY = 5
