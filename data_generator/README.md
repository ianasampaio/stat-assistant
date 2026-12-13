# data_generator

Gera a base sintética e carrega no banco, em duas fases:

```
data_generator/
├── synthea/             1. gera os bundles FHIR em output/ (Synthea, Java)
│   ├── generate.sh
│   └── README.md        reprodutibilidade da geração
└── etl/                 2. lê os bundles, adapta ao contexto brasileiro e grava no banco (Python)
    ├── config.py              seed, cadastros fictícios e parâmetros dos sorteios
    ├── data/
    │   ├── snomed_procedure_classification.csv   o que gera honorário e o código TUSS
    │   └── tuss_prices.csv                       preço base fictício por código TUSS
    ├── extract.py             leitura dos bundles
    ├── ids.py                 UUIDs determinísticos a partir das chaves naturais
    ├── load_master_data.py    hospitais, médicos, vínculos, convênios e motivos de glosa
    ├── adapt_billing.py       guias, glosas, recursos e EOB
    ├── adapt_payout.py        regras de repasse e fechamentos mensais
    ├── load_billing.py        gravação das guias e do repasse, com checagem das invariantes
    └── load_all.py            comando único: gera e grava tudo numa transação
```

## Uso

A partir da raiz do repositório:

```bash
data_generator/synthea/generate.sh                 # 1. bundles FHIR em output/
docker compose up -d                               #    banco (schema em db/schema.sql)
.venv/bin/python -m data_generator.etl.load_all    # 2. carga completa
.venv/bin/pytest                                   # testes da adaptação (sem banco)
```

O schema só é aplicado quando o volume do banco está vazio. Depois de mudar o
`db/schema.sql`, recrie o banco com `docker compose down -v && docker compose up -d`
e rode a carga de novo.

Use sempre o `load_all`: a carga dos cadastros faz `TRUNCATE ... CASCADE`, que
também apaga as guias e o repasse. Rodar `load_master_data` sozinho deixa o
banco só com os cadastros.

## Regras do ETL

- **Determinístico:** todo sorteio usa um `random.Random` com a seed do `config.py`, nunca o `random` global; a Faker usa `seed_instance`. Listas de arquivos e recursos são ordenadas antes de qualquer sorteio. Os sorteios de cada guia (hospital, glosa, datas) e de cada vínculo (exceção de repasse) usam uma instância própria, com a seed, o propósito e o id da guia ou do vínculo (`f"{seed}:denial:{claim_id}"`): incluir ou tirar uma guia não muda o sorteio das outras.
- **Idempotente:** cada carga apaga e recarrega as tabelas dentro de uma transação. Rodar duas vezes dá o mesmo resultado que rodar uma.
- **Em etapas:** extrair, adaptar e gravar ficam em funções separadas. A adaptação não acessa o banco e pode ser testada sozinha.
- **Verificado na gravação:** ao fim da carga, `load_billing.py` confere as invariantes do [docs/dados.md](../docs/dados.md#9-invariantes) com SQL. Qualquer violação desfaz a carga inteira.
