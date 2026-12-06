-- stat-assistant database schema (PostgreSQL)
--
-- source_id columns hold the Synthea identifier of each row. They exist only
-- for loading and traceability: never shown to the physician, never sent to
-- the LLM.

CREATE TABLE physician (
  id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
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
  id    integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name  text NOT NULL UNIQUE,
  cnpj  char(14) NOT NULL UNIQUE CHECK (cnpj ~ '^[0-9A-Z]{12}[0-9]{2}$')  -- no punctuation; first 12 chars may be letters (alphanumeric CNPJ, July 2026)
);

-- Fictitious health insurers (convênios), plus self-pay. Created by the load script.
CREATE TABLE payer (
  id        integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name      text    NOT NULL UNIQUE,
  ans_code  char(6) UNIQUE CHECK (ans_code ~ '^[0-9]{6}$')  -- ANS registry number; NULL for self-pay
);

-- Denial (glosa) reasons from TISS table 38. The type belongs to the reason,
-- stored once here; the repasse rule decides how much the physician gets per type.
CREATE TABLE denial_reason (
  id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tiss_code    text NOT NULL UNIQUE CHECK (tiss_code ~ '^[0-9]{4}$'),
  description  text NOT NULL,  -- official ANS wording, verbatim
  denial_type  text NOT NULL CHECK (denial_type IN ('administrative', 'technical'))
);

-- Which hospitals each physician works at (many-to-many).
CREATE TABLE physician_hospital (
  physician_id  integer NOT NULL REFERENCES physician (id),
  hospital_id   integer NOT NULL REFERENCES hospital (id),
  PRIMARY KEY (physician_id, hospital_id)
);
