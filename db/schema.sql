-- stat-assistant database schema (PostgreSQL)
--
-- source_id columns hold the Synthea identifier of each row. They exist only
-- for loading and traceability: never shown to the physician, never sent to
-- the LLM.
--
-- Primary keys are UUIDs. The load script derives them from each row's natural
-- key (uuid5, see data_generator/etl/ids.py), so a reload gives every row the
-- same id: the physician id in the access token keeps pointing to the same
-- physician. The default only serves rows created outside the load.

-- Needed by the EXCLUDE constraint on payout_rule (uuid equality in a GiST index).
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE physician (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source_id   text    NOT NULL UNIQUE,  -- Synthea NPI
  name        text    NOT NULL,
  crm_number  text    NOT NULL CHECK (crm_number ~ '^[0-9]{1,8}$'),
  crm_state   char(2) NOT NULL CHECK (crm_state IN (
                'AC','AL','AP','AM','BA','CE','DF','ES','GO','MA','MT','MS','MG','PA',
                'PB','PR','PE','PI','RJ','RN','RS','SC','SE','SP','TO')),
  UNIQUE (crm_number, crm_state)
);

-- Fictitious hospitals, created by the load script (not from Synthea).
CREATE TABLE hospital (
  id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name  text NOT NULL UNIQUE,
  cnpj  char(14) NOT NULL UNIQUE CHECK (cnpj ~ '^[0-9A-Z]{12}[0-9]{2}$')  -- no punctuation; first 12 chars may be letters (alphanumeric CNPJ, July 2026)
);

-- Fictitious health insurers (convênios), plus self-pay. Created by the load script.
CREATE TABLE payer (
  id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name      text    NOT NULL UNIQUE,
  ans_code  char(6) UNIQUE CHECK (ans_code ~ '^[0-9]{6}$')  -- ANS registry number; NULL for self-pay
);

-- Denial (glosa) reasons from TISS table 38. The type belongs to the reason,
-- stored once here; the payout rule decides how much the physician gets per type.
CREATE TABLE denial_reason (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tiss_code    text NOT NULL UNIQUE CHECK (tiss_code ~ '^[0-9]{4}$'),
  description  text NOT NULL,  -- official ANS wording, verbatim
  denial_type  text NOT NULL CHECK (denial_type IN ('administrative', 'technical'))
);

-- Which hospitals each physician works at (many-to-many).
CREATE TABLE physician_hospital (
  physician_id  uuid    NOT NULL REFERENCES physician (id),
  hospital_id   uuid    NOT NULL REFERENCES hospital (id),
  PRIMARY KEY (physician_id, hospital_id)
);

-- Patients: only what billing and denial coherence need. No name, no address,
-- birth year instead of birth date (see docs/dados.md, section 8).
CREATE TABLE patient (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source_id   text    NOT NULL UNIQUE,  -- Synthea Patient id
  gender      text    NOT NULL CHECK (gender IN ('female', 'male')),
  birth_year  integer NOT NULL CHECK (birth_year BETWEEN 1900 AND 2100)
);

-- Guias. An original guia comes from one Synthea Claim (one encounter); an appeal
-- (recurso de glosa) is a new guia pointing to the original by related_claim_id.
-- Never updated after load.
CREATE TABLE claim (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  number            text    NOT NULL UNIQUE CHECK (number ~ '^[GR][0-9]{7}$'),  -- guia number at the provider; R = appeal
  source_id         text    UNIQUE,  -- Synthea Claim id; NULL for appeals
  related_claim_id  uuid    REFERENCES claim (id),  -- appeals only: the original guia
  physician_id      uuid    NOT NULL REFERENCES physician (id),
  hospital_id       uuid    NOT NULL REFERENCES hospital (id),
  payer_id          uuid    NOT NULL REFERENCES payer (id),
  patient_id        uuid    NOT NULL REFERENCES patient (id),
  encounter_class   text    NOT NULL CHECK (encounter_class IN ('AMB', 'EMER', 'IMP', 'HH', 'VR')),
  service_date      date    NOT NULL,  -- date of the encounter
  submitted_at      date    NOT NULL CHECK (submitted_at >= service_date),
  total_amount      numeric(12, 2) NOT NULL CHECK (total_amount > 0),
  CHECK ((related_claim_id IS NULL) = (source_id IS NOT NULL)),
  CHECK ((related_claim_id IS NULL) = (number LIKE 'G%')),
  -- the physician works at the hospital of the guia
  FOREIGN KEY (physician_id, hospital_id) REFERENCES physician_hospital (physician_id, hospital_id)
);

-- Lines of a guia: the consultation and the procedures the physician performed.
CREATE TABLE claim_item (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  claim_id         uuid     NOT NULL REFERENCES claim (id),
  sequence         integer  NOT NULL CHECK (sequence > 0),
  tuss_code        char(8)  NOT NULL CHECK (tuss_code ~ '^[0-9]{8}$'),
  description      text     NOT NULL,  -- TUSS table 22 wording
  kind             text     NOT NULL CHECK (kind IN ('consultation', 'procedure')),
  amount           numeric(12, 2) NOT NULL CHECK (amount > 0),  -- charged
  related_item_id  uuid     REFERENCES claim_item (id),  -- appeals only: the contested original item
  UNIQUE (claim_id, sequence)
);

-- Payer response to a guia (demonstrativo de análise de conta). One per guia, at most;
-- a guia without one is still waiting. Never updated after load.
CREATE TABLE claim_response (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  claim_id     uuid    NOT NULL UNIQUE REFERENCES claim (id),
  received_at  date    NOT NULL
);

CREATE TABLE claim_response_item (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  claim_response_id  uuid    NOT NULL REFERENCES claim_response (id),
  claim_item_id      uuid    NOT NULL UNIQUE REFERENCES claim_item (id),
  approved_amount    numeric(12, 2) NOT NULL CHECK (approved_amount >= 0),
  denied_amount      numeric(12, 2) NOT NULL CHECK (denied_amount >= 0),  -- glosa
  denial_reason_id   uuid    REFERENCES denial_reason (id),
  CHECK ((denied_amount > 0) = (denial_reason_id IS NOT NULL))
);

-- Final result of each original guia, rebuilt from claims and responses on every
-- load: partial while an appeal is pending, final otherwise.
CREATE TABLE explanation_of_benefit (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  claim_id          uuid    NOT NULL UNIQUE REFERENCES claim (id),  -- original guia
  status            text    NOT NULL CHECK (status IN ('partial', 'final')),
  submitted_amount  numeric(12, 2) NOT NULL,
  denied_amount     numeric(12, 2) NOT NULL,  -- glosa in the first response
  recovered_amount  numeric(12, 2) NOT NULL,  -- won back in appeal
  paid_amount       numeric(12, 2) NOT NULL,
  CHECK (0 <= recovered_amount AND recovered_amount <= denied_amount AND denied_amount <= submitted_amount),
  CHECK (paid_amount = submitted_amount - denied_amount + recovered_amount)
);

CREATE TABLE explanation_of_benefit_item (
  id                         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  explanation_of_benefit_id  uuid    NOT NULL REFERENCES explanation_of_benefit (id),
  claim_item_id              uuid    NOT NULL UNIQUE REFERENCES claim_item (id),  -- original item
  submitted_amount           numeric(12, 2) NOT NULL,
  denied_amount              numeric(12, 2) NOT NULL,
  recovered_amount           numeric(12, 2) NOT NULL,
  paid_amount                numeric(12, 2) NOT NULL,
  denial_reason_id           uuid    REFERENCES denial_reason (id),  -- reason of the first denial
  CHECK (0 <= recovered_amount AND recovered_amount <= denied_amount AND denied_amount <= submitted_amount),
  CHECK (paid_amount = submitted_amount - denied_amount + recovered_amount),
  CHECK ((denied_amount > 0) = (denial_reason_id IS NOT NULL))
);

-- Payout rules. physician_id NULL = the hospital's general rule; otherwise an
-- exception for that physician, who must work at the hospital. Rules are never
-- edited: a new one closes the previous (valid_to, exclusive; NULL = still valid).
-- Same level, same hospital (and physician): periods never overlap. "No gaps in the
-- general rule" is checked by the load.
CREATE TABLE payout_rule (
  id                                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  hospital_id                       uuid    NOT NULL REFERENCES hospital (id),
  physician_id                      uuid    REFERENCES physician (id),
  fee_percentage                    numeric(5, 2) NOT NULL CHECK (fee_percentage BETWEEN 0 AND 100),
  administrative_denial_percentage  numeric(5, 2) NOT NULL CHECK (administrative_denial_percentage BETWEEN 0 AND 100),
  technical_denial_percentage       numeric(5, 2) NOT NULL CHECK (technical_denial_percentage BETWEEN 0 AND 100),
  valid_from                        date NOT NULL,
  valid_to                          date CHECK (valid_to > valid_from),
  FOREIGN KEY (physician_id, hospital_id) REFERENCES physician_hospital (physician_id, hospital_id),
  EXCLUDE USING gist (
    hospital_id WITH =,
    (coalesce(physician_id, '00000000-0000-0000-0000-000000000000')) WITH =,
    daterange(valid_from, valid_to) WITH &&
  )
);

-- Monthly payout statement of a physician at a hospital. closed_at NULL = month
-- still open. A closed statement is never changed: later corrections go into the
-- statement of the month they happen.
CREATE TABLE payout_statement (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  physician_id     uuid    NOT NULL REFERENCES physician (id),
  hospital_id      uuid    NOT NULL REFERENCES hospital (id),
  reference_month  date    NOT NULL CHECK (extract(day FROM reference_month) = 1),
  closed_at        date    CHECK (closed_at > reference_month),
  total_amount     numeric(12, 2) NOT NULL,
  UNIQUE (physician_id, hospital_id, reference_month)
);

-- One line per payout event of an original guia item, with the calculation memory:
--   base       = approved + administrative_denied x admin% + technical_denied x technical%
--   calculated = base x fee%  (the payout the item is worth with the values of that day)
--   amount     = calculated - previously_paid
-- kind 'initial' comes with the first response; 'adjustment' with an appeal response
-- that changed the values. Percentages are those of rule_id, valid on the service date.
CREATE TABLE payout_item (
  id                            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  payout_statement_id          uuid    NOT NULL REFERENCES payout_statement (id),
  claim_item_id                 uuid    NOT NULL REFERENCES claim_item (id),
  payout_rule_id               uuid    NOT NULL REFERENCES payout_rule (id),
  kind                          text    NOT NULL CHECK (kind IN ('initial', 'adjustment')),
  event_date                    date    NOT NULL,
  item_amount                   numeric(12, 2) NOT NULL,
  approved_amount               numeric(12, 2) NOT NULL,
  administrative_denied_amount  numeric(12, 2) NOT NULL,
  technical_denied_amount       numeric(12, 2) NOT NULL,
  base_amount                   numeric(12, 2) NOT NULL,
  calculated_amount             numeric(12, 2) NOT NULL,
  previously_paid_amount        numeric(12, 2) NOT NULL,
  amount                        numeric(12, 2) NOT NULL,
  CHECK (approved_amount + administrative_denied_amount + technical_denied_amount = item_amount),
  CHECK (amount = calculated_amount - previously_paid_amount),
  CHECK (kind = 'adjustment' OR previously_paid_amount = 0),
  UNIQUE (claim_item_id, event_date)
);
