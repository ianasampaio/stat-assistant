#!/usr/bin/env bash
# Gera a base sintética do stat-assistant com o Synthea.
#
# Os dados não são versionados: este script é a fonte da verdade.
# Mesmo jar + mesmos parâmetros = mesma base, arquivo por arquivo.
#
# Uso:
#   data_generator/synthea/generate.sh            # gera em ./output
#   OUTPUT_DIR=/tmp/x data_generator/synthea/generate.sh

set -euo pipefail

# --- Versão do Synthea (fixada pelo hash) -----------------------------------
# O jar do v4.0.0 se identifica como "v3.4.0-18-ga07a65555" no metadata.
SYNTHEA_VERSION="v4.0.0"
SYNTHEA_URL="https://github.com/synthetichealth/synthea/releases/download/${SYNTHEA_VERSION}/synthea-with-dependencies.jar"
SYNTHEA_SHA256="ed43c20ad40ba5c3bc724503a5af032715fe3c491620b766148e7c2361e6ecc1"

# --- Parâmetros da geração --------------------------------------------------
SEED=42                     # população (pacientes)
CLINICIAN_SEED=1795872639007  # médicos e organizações; sem ela, sai aleatória
REFERENCE_DATE=20261128     # "hoje" da simulação; sem ela, usa a data atual
END_DATE=20261128
POPULATION=100              # vivos; os mortos na simulação também são exportados
STATE="Massachusetts"

# --- Caminhos -----------------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
JAR="${JAR:-$SCRIPT_DIR/synthea-with-dependencies.jar}"
OUTPUT_DIR="${OUTPUT_DIR:-$REPO_ROOT/output}"

command -v java >/dev/null || { echo "erro: Java 17+ não encontrado" >&2; exit 1; }

if [[ ! -f "$JAR" ]]; then
  echo "Baixando Synthea ${SYNTHEA_VERSION}..."
  curl -fL --progress-bar -o "$JAR" "$SYNTHEA_URL"
fi

echo "${SYNTHEA_SHA256}  ${JAR}" | sha256sum --check --quiet || {
  echo "erro: o hash de $JAR não é o do Synthea ${SYNTHEA_VERSION}; apague o arquivo e rode de novo" >&2
  exit 1
}

if [[ -d "$OUTPUT_DIR/fhir" ]]; then
  echo "erro: $OUTPUT_DIR/fhir já existe; apague antes de gerar de novo" >&2
  exit 1
fi

java -jar "$JAR" \
  -s "$SEED" \
  -r "$REFERENCE_DATE" \
  -e "$END_DATE" \
  -cs "$CLINICIAN_SEED" \
  -p "$POPULATION" \
  --generate.thread_pool_size=1 \
  --exporter.baseDirectory="$OUTPUT_DIR/" \
  "$STATE"
