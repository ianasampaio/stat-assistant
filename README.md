# stat-assistant

> **Status:** em construção

Um assistente onde o médico faz perguntas sobre a própria produção, os repasses e as regras dos convênios. Ele responde com números corretos e citando as fontes, sem nunca mostrar dados que o usuário não pode ver e sem enviar dados pessoais para o modelo de IA.

## Etapas

- [x] **Etapa 1: base de dados sintética.** Dados clínicos em FHIR R4 gerados com o [Synthea](https://github.com/synthetichealth/synthea), adaptados ao contexto brasileiro (TUSS, TISS, convênios, glosas e repasse) e carregados no Postgres.

## Etapa 1: base de dados sintética

Nenhum dado é de paciente real. Os dados (`output/`) e o binário do Synthea não são versionados (ver [.gitignore](.gitignore)).

### Requisitos

- Java 17 ou superior
- `curl` e `sha256sum`. O script baixa o Synthea sozinho na primeira execução.
- Python 3.11 ou superior
- Docker com Docker Compose

### Gerando os dados

```bash
data_generator/synthea/generate.sh
```

A geração leva cerca de 30 segundos e grava em `output/`. Rodar de novo produz exatamente os mesmos arquivos. Detalhes em [data_generator/synthea/README.md](data_generator/synthea/README.md).

### Parâmetros

| Parâmetro | Valor |
|---|---|
| Versão do Synthea | `v4.0.0` |
| Seed | `42` |
| Data de referência | 2026-11-28 |
| Estado | Massachusetts |
| Histórico | 10 anos |
| Módulos | todos |
| Pacientes | 113 |

O pedido é de 100 pacientes vivos. O Synthea também exporta os que morreram durante a simulação, por isso saem 113. Os parâmetros completos ficam em `output/metadata/*.json`.

### Carregando no banco

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
docker compose up -d                              # Postgres com pgvector; schema em db/schema.sql
.venv/bin/python -m data_generator.etl.load_all   # adapta e carrega tudo numa transação
.venv/bin/pytest                                  # testes da adaptação (não precisam do banco)
```

A carga lê os arquivos de `output/fhir/` e grava cadastros (médicos, hospitais, convênios, motivos de glosa), guias com glosas e recursos, o fechamento de cada guia e o repasse mensal de cada médico. Ela é determinística: rodar de novo gera o mesmo banco, com os mesmos ids. Ao fim, confere as invariantes dos dados e desfaz tudo se alguma falhar.

O schema só é aplicado com o volume do banco vazio. Se o `db/schema.sql` mudar, recrie com `docker compose down -v && docker compose up -d` e rode a carga de novo.

Detalhes da adaptação em [data_generator/README.md](data_generator/README.md). O dicionário de dados fica em [docs/dados.md](docs/dados.md), e as decisões de projeto em [docs/decisoes.md](docs/decisoes.md).
