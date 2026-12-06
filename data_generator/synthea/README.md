# data_generator/synthea

Gera a base sintética do stat-assistant com o [Synthea](https://github.com/synthetichealth/synthea).

**Os dados gerados não são versionados.** A fonte da verdade é o [generate.sh](generate.sh): mesmo jar e mesmos parâmetros produzem a mesma base, arquivo por arquivo. Assim o repositório fica leve e qualquer pessoa recria os dados quando precisar.

## Uso

```bash
data_generator/synthea/generate.sh                     # grava em ./output
OUTPUT_DIR=/outro/caminho data_generator/synthea/generate.sh
```

Na primeira execução o script baixa o `synthea-with-dependencies.jar` (cerca de 200 MB) para esta pasta. O jar também não é versionado.

O script se recusa a gerar por cima de uma base existente. Para regenerar, apague `output/` antes.

## Como a reprodutibilidade é garantida

| O que varia | Como o script fixa |
|---|---|
| Versão do Synthea | O jar do `v4.0.0` é conferido pelo SHA-256. Esse jar se identifica como `v3.4.0-18-ga07a65555` no metadata; é o asset oficial do v4.0.0 mesmo assim. |
| Pacientes | `-s 42` |
| Médicos e organizações | `-cs 1795872639007`. Sem ela, o Synthea usa o instante da execução. O nome dos arquivos `hospitalInformation*` e `practitionerInformation*` vem da data de referência, não desta seed. |
| "Hoje" da simulação | `-r 20261128 -e 20261128`. Sem isso o Synthea usa o instante da execução, e idades e datas mudam a cada rodada. |
| Ordem de execução | `--generate.thread_pool_size=1`. Com várias threads, alguns campos variam entre execuções (ex.: referência ao local "Patient's Home" saindo como `null`). |

Para mudar qualquer parâmetro, edite as variáveis no topo do `generate.sh`. Qualquer mudança gera uma base diferente, então atualize a tabela de parâmetros do [README principal](../../README.md).
