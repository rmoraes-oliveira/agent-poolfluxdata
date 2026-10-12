#!/usr/bin/env bash
# Backup diário do Postgres (pg_dump em formato custom) com retenção.
#
#   scripts/backup_pg.sh [DESTINO] [DIAS_DE_RETENCAO]
#
# Padrões: DESTINO=~/poolflux-backups, retenção=14 dias.
# Aponte DESTINO para uma pasta sincronizada (iCloud/Drive) ou outro disco:
# um backup no mesmo SSD não protege contra perda do notebook.
#
# Restaurar:  pg_restore -U poolflux -d poolfluxdata --clean --if-exists arquivo.dump
set -euo pipefail

cd "$(dirname "$0")/.."

DEST="${1:-$HOME/poolflux-backups}"
DIAS="${2:-14}"
COMPOSE=(docker compose --env-file .env.prod
  -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.tunnel.yml)

mkdir -p "$DEST"
ARQ="$DEST/poolfluxdata_$(date +%Y%m%d_%H%M%S).dump"

"${COMPOSE[@]}" exec -T postgres pg_dump -U poolflux -Fc poolfluxdata > "$ARQ"

# Dump vazio ou truncado = falha silenciosa de backup; melhor falhar alto.
if [ ! -s "$ARQ" ]; then
  echo "backup vazio: $ARQ" >&2
  rm -f "$ARQ"
  exit 1
fi

find "$DEST" -name 'poolfluxdata_*.dump' -mtime +"$DIAS" -delete
echo "ok: $ARQ ($(du -h "$ARQ" | cut -f1))"
