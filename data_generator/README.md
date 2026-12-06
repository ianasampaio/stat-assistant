# data_generator

Gera a base sintética e carrega no banco, em duas fases:

```
data_generator/
├── synthea/             1. gera os bundles FHIR em output/ (Synthea, Java)
│   ├── generate.sh
│   └── README.md        reprodutibilidade da geração
└── etl/                 2. lê os bundles, adapta ao contexto brasileiro e grava no banco (Python)
    ├── config.py        seed, hospitais e parâmetros dos sorteios
    ├── extract.py       leitura dos bundles
    └── load_master_data.py   hospitais, médicos e vínculos
```

## Uso

A partir da raiz do repositório:

```bash
data_generator/synthea/generate.sh                 # 1. bundles FHIR em output/
docker compose up -d                               #    banco (schema em db/schema.sql)
.venv/bin/python -m data_generator.etl.load_master_data   # 2. carga
.venv/bin/pytest                                   # testes da adaptação (sem banco)
```

## Regras do ETL

- **Determinístico:** todo sorteio usa um `random.Random` com a seed do `config.py`, nunca o `random` global; a Faker usa `seed_instance`. Listas de arquivos e recursos são ordenadas antes de qualquer sorteio.
- **Idempotente:** cada carga apaga e recarrega as tabelas dentro de uma transação. Rodar duas vezes dá o mesmo resultado que rodar uma.
- **Em etapas:** extrair, adaptar e gravar ficam em funções separadas. A adaptação não acessa o banco e pode ser testada sozinha.
