#!/usr/bin/env bash
# Define a senha de login do papel poolflux_app (worker, scheduler e webhook), a partir de
# APP_DB_PASSWORD do .env.prod (ou "poolflux_app" no desenvolvimento). Rode depois das migrations
# e sempre que trocar a senha:  scripts/set_app_db_password.sh [ARQUIVO_ENV]
set -euo pipefail
cd "$(dirname "$0")/.."
ENVFILE="${1:-.env.prod}"
PASS="poolflux_app"
if [ -f "$ENVFILE" ]; then
  FROM_FILE="$(grep -E '^APP_DB_PASSWORD=' "$ENVFILE" | head -1 | cut -d= -f2- | sed -E 's/[[:space:]]*#.*$//')"
  [ -n "$FROM_FILE" ] && PASS="$FROM_FILE"
fi
case "$PASS" in *"'"*) echo "a senha não pode conter aspas simples" >&2; exit 1;; esac
COMPOSE=(docker compose --env-file "$ENVFILE" -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.tunnel.yml)
"${COMPOSE[@]}" exec -T postgres psql -U poolflux -d poolfluxdata -v ON_ERROR_STOP=1 \
  -c "alter role poolflux_app login password '$PASS'" > /dev/null
echo "ok: senha do papel poolflux_app definida"
