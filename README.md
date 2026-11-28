# stat-assistant

> **Status:** em construção

Um assistente onde o médico faz perguntas sobre a própria produção, os repasses e as regras dos convênios. Ele responde com números corretos e citando as fontes, sem nunca mostrar dados que o usuário não pode ver e sem enviar dados pessoais para o modelo de IA.

## Etapas

- [ ] **Etapa 1: base de dados sintética.** Dados clínicos em FHIR R4 gerados com o [Synthea](https://github.com/synthetichealth/synthea), usados como base para análise estatística.

## Etapa 1: base de dados sintética

Nenhum dado é de paciente real. Os dados (`output/`) e o binário do Synthea não são versionados (ver [.gitignore](.gitignore)).

### Requisitos

- Java 17 ou superior
- `synthea-with-dependencies.jar` na raiz do projeto, baixado da [página de releases do Synthea](https://github.com/synthetichealth/synthea/releases)

### Gerando os dados

```bash
java -jar synthea-with-dependencies.jar -s 42 -p 100 Massachusetts
```

### Execução atual

| Parâmetro | Valor |
|---|---|
| Versão do Synthea | `v3.4.0` |
| Seed | `42` |
| Estado | Massachusetts |
| Histórico | 10 anos |
| Módulos | todos |
| Pacientes | 112 |

O pedido foi de 100 pacientes vivos. O Synthea também exporta os que morreram durante a simulação, por isso saem 112. Os parâmetros completos ficam em `output/metadata/*.json`.
