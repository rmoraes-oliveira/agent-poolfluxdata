#!/usr/bin/env bash
# Backup do Postgres (pg_dump em formato custom) com retenção e cópia externa.
#
#   scripts/backup_pg.sh [DESTINO] [DIAS_DE_RETENCAO]
#
# Padrões: DESTINO=~/poolflux-backups, retenção=14 dias.
# Cópia externa: se BACKUP_EXTRA_DEST apontar para uma pasta (ex.: iCloud Drive,
# disco externo), o dump também é copiado para lá. Um backup só no mesmo SSD
# não protege contra perda do notebook.
#
# Restaurar: scripts/restore_pg.sh ARQUIVO.dump
set -euo pipefail

cd "$(dirname "$0")/.."

DEST="${1:-$HOME/poolflux-backups}"
DIAS="${2:-14}"
EXTRA="${BACKUP_EXTRA_DEST:-}"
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
# Um dump que o pg_restore não consegue listar também não serve.
if ! "${COMPOSE[@]}" exec -T postgres pg_restore -l < "$ARQ" > /dev/null; then
  echo "backup corrompido: $ARQ" >&2
  exit 1
fi

find "$DEST" -name 'poolfluxdata_*.dump' -mtime +"$DIAS" -delete
echo "ok: $ARQ ($(du -h "$ARQ" | cut -f1))"

if [ -n "$EXTRA" ]; then
  # A cópia externa não pode derrubar o backup local, mas a falha precisa aparecer no log.
  if mkdir -p "$EXTRA" && cp "$ARQ" "$EXTRA/" \
     && find "$EXTRA" -name 'poolfluxdata_*.dump' -mtime +"$DIAS" -delete; then
    echo "ok: cópia externa em $EXTRA"
  else
    echo "AVISO: cópia externa FALHOU em $EXTRA (no macOS, o launchd precisa de Acesso Total ao Disco para /bin/bash)" >&2
  fi
fi
