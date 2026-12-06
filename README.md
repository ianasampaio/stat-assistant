# stat-assistant

> **Status:** em construção

Um assistente onde o médico faz perguntas sobre a própria produção, os repasses e as regras dos convênios. Ele responde com números corretos e citando as fontes, sem nunca mostrar dados que o usuário não pode ver e sem enviar dados pessoais para o modelo de IA.

## Etapas

- [ ] **Etapa 1: base de dados sintética.** Dados clínicos em FHIR R4 gerados com o [Synthea](https://github.com/synthetichealth/synthea), usados como base para análise estatística.

## Etapa 1: base de dados sintética

Nenhum dado é de paciente real. Os dados (`output/`) e o binário do Synthea não são versionados (ver [.gitignore](.gitignore)).

### Requisitos

- Java 17 ou superior
- `curl` e `sha256sum`. O script baixa o Synthea sozinho na primeira execução.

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
