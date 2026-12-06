# Dados

> Todos os dados deste projeto são sintéticos. Nenhum paciente, médico
> ou valor corresponde a pessoas ou operações reais.

## 1. Origem e reprodução

- **Gerador:** Synthea `v4.0.0`, conferido pelo SHA-256 do `.jar`. O jar se identifica como `v3.4.0-18-ga07a65555` no metadata, mas é o asset oficial do v4.0.0.
- **Comando:** `data_generator/synthea/generate.sh`. O script baixa o jar e roda:

  ```bash
  java -jar synthea-with-dependencies.jar -s 42 -r 20261128 -e 20261128 \
    -cs 1795872639007 -p 100 --generate.thread_pool_size=1 Massachusetts
  ```

- **Reprodutibilidade:** a mesma seed **e** os mesmos parâmetros geram os mesmos arquivos, byte a byte. Só a seed não basta:
  - sem `-r`/`-e`, o Synthea usa o instante da execução e as datas mudam;
  - sem `-cs`, os médicos e as organizações mudam;
  - com mais de uma thread, alguns campos variam entre execuções.

  Detalhes em [data_generator/synthea/README.md](../data_generator/synthea/README.md).
- **Versionamento:** os dados gerados (`output/`) e o jar não são versionados (ver `.gitignore`).

Decisão de usar dados sintéticos: [decisoes.md](decisoes.md#dados-sintéticos-gerados-pelo-synthea).

## 2. Visão geral do volume

| Item | Quantidade |
|---|---:|
| Arquivos em `output/fhir/` | 115 (113 pacientes + 2 de cadastro), 353 MB |
| Pacientes | 113 (100 vivos pedidos + 13 que morreram na simulação) |
| Recursos nos arquivos de paciente | 115.451 |
| Atendimentos (Encounter) | 6.626 |
| Claims (cada uma com um EOB) | 10.425: 6.103 professional, 523 institutional, 3.799 pharmacy |
| Cadastros | 278 Organization, 279 Location, 278 Practitioner, 278 PractitionerRole |

A distribuição por paciente é **muito desigual**. A mediana é de 585 recursos e 39 atendimentos, mas os extremos vão de 68 recursos e 3 atendimentos (um bebê) a 14.128 recursos e 619 atendimentos. Médias por paciente enganam; prefira medianas e percentis.

## 3. Recursos FHIR utilizados

Os 113 arquivos de paciente são Bundles `transaction`. Organizações, locais e médicos ficam **só** nos dois arquivos de cadastro (`hospitalInformation*.json` e `practitionerInformation*.json`, Bundles `batch`); os pacientes apenas apontam para eles.

| Recurso | Qtd. | Papel no projeto | Usado? |
|---|---:|---|---|
| Encounter | 6.626 | Atendimento: quem, quando, onde | Sim |
| Claim | 10.425 | Cobrança ao convênio | Sim (exceto farmácia) |
| ExplanationOfBenefit | 10.425 | Resultado da cobrança: valor pago | Sim |
| Patient | 113 | Paciente | Sim (mascarado, ver §8) |
| Practitioner | 278 | Médico, identificado pelo NPI | Sim |
| PractitionerRole | 278 | Vínculo médico ↔ organização e especialidade | Sim |
| Organization | 278 | Clínica ou hospital prestador | Sim |
| Location | 279 | Endereço físico do atendimento | Sim |
| Procedure | 13.221 | Procedimento realizado | Não. O código já vem no item da Claim |
| Condition | 3.357 | Diagnóstico | Não. A Claim aponta para ele em `diagnosis[]` |
| MedicationRequest | 3.799 | Prescrição; origem das Claims de farmácia | Não |
| Observation | 42.535 | Exames, sinais vitais, questionários | Não |
| DiagnosticReport | 11.012 | Laudo de exame, com nota clínica | Não |
| DocumentReference | 6.626 | Nota clínica do atendimento (texto em base64) | Não |
| Immunization | 1.672 | Vacina | Não |
| Medication / MedicationAdministration | 1.731 cada | Remédio aplicado em internação; não gera Claim | Não |
| SupplyDelivery, Device | 915 / 159 | Insumos e aparelhos | Não |
| CareTeam / CarePlan | 370 cada | Plano de cuidado | Não |
| AllergyIntolerance | 129 | Alergias | Não |
| ImagingStudy | 122 | Metadados de exame de imagem | Não |
| Provenance | 113 | Autoria do registro | Não |

## 4. Como os recursos se ligam

Dentro do arquivo do paciente, as referências são `urn:uuid:<id>`. Para os cadastros, são buscas pelo identificador: `Practitioner?identifier=http://hl7.org/fhir/sid/us-npi|<NPI>` e `Organization?identifier=https://github.com/synthetichealth/synthea|<uuid>`. Por isso a chave dos cadastros é o `identifier.value`, não o `id` do recurso.

```mermaid
graph LR
  EOB[ExplanationOfBenefit] -->|claim.reference| Claim
  EOB -->|provider / careTeam 0 .provider| Practitioner
  Claim -->|item 0 .encounter| Encounter
  Claim -->|provider| Organization
  Claim -->|facility| Location
  Claim -->|patient| Patient
  Claim -.->|prescription, só farmácia| MedicationRequest
  MedicationRequest -->|requester| Practitioner
  Encounter -->|participant 0 .individual| Practitioner
  Encounter -->|serviceProvider| Organization
  Encounter -->|subject| Patient
  PractitionerRole -->|practitioner| Practitioner
  PractitionerRole -->|organization| Organization
  Location -->|managingOrganization| Organization
```

Regras observadas (100% da base atual):

- Cada Claim tem exatamente um EOB, ligados por `EOB.claim.reference`. O mesmo id aparece em `EOB.identifier` (system `…/clm_id`).
- Os itens do EOB correspondem aos da Claim pelo `sequence`: mesma quantidade, mesma ordem e mesmo código.
- Só o **primeiro item** da Claim aponta para o atendimento (`item[0].encounter`), e cada Claim aponta para exatamente um.
- Cada Encounter tem exatamente **uma** Claim professional ou institutional, mais **uma Claim de farmácia por prescrição**. Um atendimento chega a ter 31 Claims.
- A Claim **não cita médico nenhum**: o `provider` dela é a organização. O médico vem de `Encounter.participant[0].individual`, que é sempre igual a `EOB.provider` e a `EOB.careTeam[0].provider`.
- Todo Encounter tem exatamente um participante (um médico).
- Cada médico tem um único `PractitionerRole`, e a organização do atendimento é sempre a organização dele.
- Os outros itens da Claim se ligam por *sequence*:
  - `diagnosisSequence` → `Claim.diagnosis[]` → Condition;
  - `procedureSequence` → `Claim.procedure[]` → Procedure;
  - `informationSequence` → `Claim.supportingInfo[]` → Immunization, Device etc.

## 5. Valores no Synthea original

Todos os valores estão em USD.

| O quê | Onde fica |
|---|---|
| Cobrado (total) | `Claim.total` = `EOB.total[]` com `category = submitted`. É a **única** categoria de `EOB.total[]`. |
| Cobrado (por linha) | `Claim.item[].net` e `EOB.item[].adjudication[line_sbmtd_chrg_amt]` |
| Permitido | `adjudication[line_alowd_chrg_amt]`, sempre igual ao cobrado |
| Pago pelo plano | `EOB.payment.amount` = Σ `adjudication[line_prvdr_pmt_amt]` |
| Coparticipação do paciente | `adjudication[line_coinsrnc_amt]`, em torno de 20% do permitido |
| Franquia | `adjudication[line_bene_ptb_ddctbl_amt]`, sempre 0 |

Só as linhas com `net` são adjudicadas: 20.353 linhas têm `adjudication`, e 13.782 não têm (a linha do atendimento e as linhas de diagnóstico).

| Tipo de Claim | Cobrado (`Claim.total`) | Pago (`EOB.payment`) |
|---|---:|---:|
| professional | 13.373.190,98 | 10.882.333,47 |
| institutional | 4.629.253,85 | 3.274.964,64 |
| pharmacy | 570.765,34 | 0,00 |

A diferença entre cobrado e pago **não é glosa**. O valor permitido é sempre igual ao cobrado e todo EOB sai com `outcome = complete`. A diferença vem de três fontes:

1. **Coparticipação** do modelo americano: o paciente paga cerca de 20% do valor permitido.
2. **Linhas não adjudicadas:** o custo do atendimento entra no `Claim.total`, mas nunca é adjudicado nem pago.
3. **Farmácia:** sempre tem pagamento 0.

Além disso, `Claim.total` não fecha com a soma dos `item[].net`, nem por Claim nem no agregado. No Synthea original, o valor pago é `EOB.payment.amount`. Na base adaptada, a fonte da verdade da cobrança passa a ser Claim e ClaimResponse (ver [decisoes.md](decisoes.md)).

## 6. Transformações aplicadas (em construção)

O que o script de adaptação muda: códigos TUSS, valores da ANS,
convênios, glosas, agrupamento de médicos em hospitais.

## 7. Dicionário de dados (em construção)

O schema fica em [db/schema.sql](../db/schema.sql). A coluna "Sensível?" segue as categorias da §8. Todo `id` é `integer GENERATED ALWAYS AS IDENTITY`.

### Tabelas do banco

**`physician`**: médicos, um por Practitioner do Synthea.

| Campo | Tipo | Descrição | Sensível? |
|---|---|---|---|
| `id` | integer | Identificador interno | Não |
| `source_id` | text, único | NPI do Synthea. Só para carga e rastreabilidade: nunca mostrado ao médico nem enviado ao LLM | Quase-identificador |
| `name` | text | Nome brasileiro gerado pela Faker. **Não é único**: homônimos são possíveis | PII |
| `crm_number` | text, só dígitos | Número do CRM (fictício) | PII |
| `crm_state` | char(2), uma das 27 UFs | UF do CRM. `(crm_number, crm_state)` é único | PII |

O assistente nunca identifica um médico pelo nome, e sim pelo `id` que vem no token de acesso. Se um dia houver um perfil que pergunta por outro médico (um gestor, por exemplo), a desambiguação é pelo CRM.

**`hospital`**: hospitais fictícios do `config.py`, sem origem no Synthea.

| Campo | Tipo | Descrição | Sensível? |
|---|---|---|---|
| `id` | integer | Identificador interno | Não |
| `name` | text, único | Nome do hospital | Não |
| `cnpj` | char(14), único | CNPJ sem pontuação; aceita o formato alfanumérico | Não |

**`physician_hospital`**: em quais hospitais cada médico atende (sorteio de 1 ou 2 por médico).

| Campo | Tipo | Descrição | Sensível? |
|---|---|---|---|
| `physician_id` | integer → `physician` | Médico | Não |
| `hospital_id` | integer → `hospital` | Hospital | Não |

Chave primária `(physician_id, hospital_id)`: o mesmo vínculo não entra duas vezes.

**`payer`**: convênios fictícios, mais "Particular".

| Campo | Tipo | Descrição | Sensível? |
|---|---|---|---|
| `id` | integer | Identificador interno | Não |
| `name` | text, único | Nome do convênio | Não |
| `ans_code` | char(6), único | Registro ANS (fictício); `NULL` só no Particular | Não |

**`denial_reason`**: motivos de glosa da tabela TISS 38.

| Campo | Tipo | Descrição | Sensível? |
|---|---|---|---|
| `id` | integer | Identificador interno | Não |
| `tiss_code` | text, 4 dígitos, único | Código TISS | Não |
| `description` | text | Texto oficial da ANS, sem alteração | Não |
| `denial_type` | text | `administrative` ou `technical` | Não |

### Campos de origem (FHIR) das próximas tabelas

Atendimentos e cobranças ainda não foram carregados. Os campos abaixo são os que vão alimentar essas tabelas.

### Atendimento (Encounter)

| Campo de origem | Tipo | Descrição | Sensível? |
|---|---|---|---|
| `id` | uuid | Identificador do atendimento | Não |
| `subject.reference` | ref | Paciente | Quase-identificador (liga ao paciente) |
| `subject.display` | text | Nome do paciente, copiado | **Sim (PII)** |
| `class.code` | code | AMB (ambulatorial), EMER (emergência), IMP (internação), HH (domiciliar) | Não |
| `type[0]` | SNOMED | Tipo de atendimento | Saúde (LGPD) |
| `reasonCode[]` | SNOMED | Motivo do atendimento | Saúde (LGPD) |
| `period.start` / `period.end` | datetime | Início e fim | Quase-identificador |
| `participant[0].individual` | ref (NPI) | Médico que atendeu | Não (é o usuário do sistema) |
| `serviceProvider` | ref | Organização prestadora | Não |
| `location[0].location` | ref | Local do atendimento | Não |

### Cobrança (Claim)

| Campo de origem | Tipo | Descrição | Sensível? |
|---|---|---|---|
| `id` | uuid | Identificador da cobrança; chave com o EOB | Não |
| `type.coding[0].code` | code | professional, institutional ou pharmacy | Não |
| `patient.reference` | ref | Paciente | Quase-identificador |
| `patient.display` | text | Nome do paciente, copiado | **Sim (PII)** |
| `created`, `billablePeriod` | datetime | Data da cobrança e período cobrado | Quase-identificador |
| `provider` | ref | Organização que cobra | Não |
| `facility` | ref | Local (não existe em farmácia) | Não |
| `insurance[0].coverage.display` | text | Nome do plano (Medicaid, Aetna…) | Não |
| `diagnosis[].diagnosisReference` | ref | Diagnósticos | Saúde (LGPD) |
| `item[].sequence` | int | Número da linha | Não |
| `item[].productOrService` | SNOMED / RxNorm | O que foi cobrado | Saúde (LGPD) |
| `item[].net` | money | Valor cobrado na linha (nem toda linha tem) | Não |
| `total` | money | Total cobrado | Não |
| `prescription` | ref | Prescrição (só farmácia) | Saúde (LGPD) |

### Resultado da cobrança (ExplanationOfBenefit)

| Campo de origem | Tipo | Descrição | Sensível? |
|---|---|---|---|
| `claim.reference` | ref | Cobrança correspondente | Não |
| `provider` / `careTeam[0].provider` | ref (NPI) | Médico | Não |
| `insurer.display` | text | Plano pagador | Não |
| `contained[Coverage]` | recurso | Cobertura: plano e beneficiário | Quase-identificador |
| `outcome` | code | Sempre `complete` | Não |
| `item[].adjudication[]` | money | Cobrado, permitido, pago, coparticipação, franquia (§5) | Não |
| `total[submitted]` | money | Total cobrado | Não |
| `payment.amount` | money | Total pago pelo plano | Não |

### Paciente, médico e organização

Os campos de Patient e Practitioner estão listados na §8, porque quase todos são PII. Organization e Location têm nome, endereço, telefone e coordenadas de estabelecimentos; são dados públicos de empresa, não PII.

## 8. Dados sensíveis

### Categorias

| Categoria | Definição | Tratamento |
|---|---|---|
| **PII** | Identifica a pessoa diretamente | Removido ou mascarado. Nunca enviado ao LLM. |
| **Quase-identificador** | Sozinho não identifica, mas combinado com outros dados pode identificar (data de nascimento, CEP, datas de atendimento) | Generalizado (ex.: só o ano, CEP em 3 dígitos) ou substituído por chave opaca |
| **Saúde (LGPD)** | Dado de saúde, que é dado pessoal sensível pela LGPD (art. 5º, II) | Só sai do banco agregado ou desvinculado do paciente |

### Patient

| Campo | Exemplo | Categoria |
|---|---|---|
| `name[]`: `given`, `family`, `prefix` (`use = official` e `maiden`) | Santa373 Toy286 | PII |
| `telecom[].value` | 555-853-1461 | PII |
| `address[].line`, `city`, `postalCode` | 1049 Luettgen Viaduct Apt 19 | PII |
| `address[].extension[geolocation]` | latitude e longitude da casa | PII |
| `identifier[]` SS (SSN, 113), DL (CNH, 90), PPN (passaporte, 79) | 999-82-7326 | PII |
| `identifier[]` MR e Synthea | uuid do paciente | Quase-identificador (substituir por chave opaca) |
| `extension[patient-mothersMaidenName]` | nome de solteira da mãe | PII |
| `extension[patient-birthPlace]` | cidade de nascimento | Quase-identificador |
| `birthDate` | 1972-01-30 | Quase-identificador |
| `deceasedDateTime` (13 pacientes) | data de óbito | Quase-identificador |
| `gender`, `extension[us-core-birthsex]` | female, F | Quase-identificador |
| `extension[us-core-race]`, `extension[us-core-ethnicity]` | White, Not Hispanic | Sensível (LGPD: origem racial ou étnica) |
| `maritalStatus`, `communication[].language` | Married, en-US | Quase-identificador |
| `extension[disability-adjusted-life-years]`, `extension[quality-adjusted-life-years]` | anos de vida ajustados | Saúde (LGPD) |

### PII fora do Patient

O mascaramento não pode olhar só para o recurso Patient. A base atual tem PII nestes outros lugares:

| Onde | O que vaza | Ocorrências |
|---|---|---|
| **Nome do arquivo** (`<Nome>_<Sobrenome>_<uuid>.json`) | Nome completo do paciente | 113 de 113 |
| `Encounter.subject.display` | Nome do paciente | 6.626 |
| `Claim.patient.display` | Nome do paciente | 6.626 |
| `CareTeam.participant[].member.display` | Nome do paciente | 370 |
| `DocumentReference.content[].attachment.data` (base64) | Nota clínica em texto livre, com o primeiro nome do paciente | 6.626 de 6.626 |
| `DiagnosticReport.presentedForm[].data` (base64) | A mesma nota clínica, com o nome | 6.626 de 6.626 |
| `Observation.component[].valueString`, questionário PRAPARE (LOINC `93025-5`), componente "Address" | Endereço do paciente | 801 |
| `Observation` PRAPARE, demais componentes | Renda, moradia, prisão, refugiado, violência doméstica | Saúde/social (LGPD) |
| `Location` com `description = "Patient's Home"` | Referência à casa do paciente (sem endereço no cadastro) | — |

Campos de texto livre (`valueString`, notas em base64, `text.div`) precisam ser tratados como **potencialmente PII**, mesmo quando o exemplo visto não tem nada.

### Practitioner (o médico)

O médico é o usuário do assistente, então os dados dele aparecem para ele mesmo. Mas não podem aparecer para outro médico, nem ir para o LLM.

| Campo | Exemplo | Categoria |
|---|---|---|
| `name[]` (e o `display` em toda referência a Practitioner) | Dr. Ted955 Reilly981 | PII |
| `telecom[]` (e-mail) | Ted955.Reilly981@example.com | PII |
| `identifier[]` NPI | 9999984591 | PII (equivale ao CRM) |
| `gender` | male | Quase-identificador |
| `address[]` | endereço da clínica | Não (é o endereço da organização) |

## 9. Invariantes

Regras que os dados sempre devem cumprir, verificadas por testes.

### Na origem (Synthea), verificadas na base atual

- Toda Claim tem exatamente um EOB, e todo EOB aponta para uma Claim existente.
- O total cobrado do EOB (`total[submitted]`) é igual a `Claim.total`.
- Claim e EOB têm os mesmos itens, na mesma ordem (`sequence` e código).
- `EOB.payment.amount` = Σ `line_prvdr_pmt_amt` do EOB.
- Em cada linha adjudicada: `line_alowd_chrg_amt` = `line_prvdr_pmt_amt` + `line_coinsrnc_amt` + `line_bene_ptb_ddctbl_amt`.
- Todo Encounter tem exatamente uma Claim professional ou institutional.
- `EOB.provider` = `Encounter.participant[0].individual` da Claim correspondente.
- Toda referência a Organization, Location ou Practitioner existe nos arquivos de cadastro.

### Cadastros, garantidas hoje

Pelo banco (restrições do schema):
- CRM único por UF, com número só de dígitos e UF válida.
- CNPJ e nome de hospital únicos; um vínculo médico ↔ hospital não se repete.
- Todo `denial_type` é `administrative` ou `technical`.

Pela carga ([load_master_data.py](../data_generator/etl/load_master_data.py)):
- A quantidade de vínculos gravados é igual à sorteada; se não for, a carga inteira é desfeita.

Pelos testes ([tests/](../tests/)):
- Mesma seed, mesmo resultado; a ordem da entrada não muda o resultado.
- Todo médico tem 1 ou 2 hospitais distintos, todos do `config.py`.
- O config é consistente: todo plano mapeado aponta para um convênio existente, cada convênio tem um perfil e todo motivo citado num perfil existe.

### Após a adaptação (a implementar)

- `valor_pago = valor_cobrado − valor_glosado`, por item e no total.
- Total cobrado do EOB = total da Claim.
- Soma dos repasses de um item = repasse recalculado com os valores atuais (ver ajustes por recálculo em [decisoes.md](decisoes.md)).
- Para cada hospital, em qualquer data, existe exatamente uma regra geral vigente: sem sobreposição e sem buracos.
- Para cada médico em um hospital, existe no máximo uma exceção vigente: sem sobreposição; buracos são permitidos, porque neles vale a regra geral.
- Uma exceção de repasse só existe para um médico que atende naquele hospital.

## 10. Limitações conhecidas

- **Um médico por organização:** cada organização do Synthea tem um único médico nos atendimentos, e cada atendimento tem um único participante. Agrupamos médicos em hospitais na camada de adaptação.
- **Sem glosa:** o Synthea não gera glosa. Os padrões de glosa da adaptação são fictícios, não estatísticas reais.
- **Modelo americano:** valores em USD, planos americanos, procedimentos em SNOMED CT (sem TISS/TUSS) e coparticipação no lugar de glosa.
- **Totais não reconciliam:** `Claim.total` não fecha com a soma das linhas, e a linha do atendimento nunca é adjudicada.
- **Farmácia** sempre tem pagamento 0 e nenhuma adjudicação.
- **Valores com ruído de ponto flutuante** (ex.: `12.728000000000002`): arredondar para 2 casas.
- **Nomes com números** (`Ivan258`) são marca do Synthea, não erro.
- **Datas futuras:** alguns recursos têm data posterior à data de referência (ex.: `Provenance.recorded`).
