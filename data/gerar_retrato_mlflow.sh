#!/bin/sh
# Regenera data/mlflow_snapshot.tar.gz a partir do volume do MLflow do Compose (o que o servico mlflow-init restaura na primeira subida).
# Rode depois de executar os notebooks 01 e 02 contra o MLflow do Compose (MLFLOW_TRACKING_URI=http://localhost:5000) e, de preferencia,
# com o Compose parado ou ocioso. Guarda uma copia consistente do banco (API de backup do SQLite) e deixa de fora as previsoes fora da
# amostra (oof_*.csv.gz): sao as maiores, e nem a API nem o dashboard as usam.
#   uso: sh data/gerar_retrato_mlflow.sh [imagem-com-python]      (padrao: pluvia-api, que ja existe depois do `docker compose build`)
set -e
IMAGEM="${1:-pluvia-api}"
VOLUME="${PLUVIA_VOLUME_MLFLOW:-pluvia_mlflow_dados}"
DESTINO="$(cd "$(dirname "$0")" && pwd)"
docker run --rm -v "$VOLUME":/m:ro -v "$DESTINO":/out "$IMAGEM" sh -c '
set -e
mkdir -p /tmp/stage
tar -C /m --exclude="*oof_*.csv.gz" -cf - artefatos | tar -C /tmp/stage -xf -
python - <<PY
import sqlite3
origem = sqlite3.connect("file:/m/mlflow.db?mode=ro", uri=True)
destino = sqlite3.connect("/tmp/stage/mlflow.db")
origem.backup(destino)
PY
tar -C /tmp/stage -czf /out/mlflow_snapshot.tar.gz .
'
ls -la "$DESTINO/mlflow_snapshot.tar.gz"
