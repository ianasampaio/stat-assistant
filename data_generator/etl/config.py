"""Settings for the adaptation and load scripts."""

import os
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
