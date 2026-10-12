#!/usr/bin/env bash
# Restaura um dump do backup_pg.sh.
#
#   scripts/restore_pg.sh ARQUIVO.dump            # restaura num banco NOVO "poolflux_restore" para conferir
#   scripts/restore_pg.sh ARQUIVO.dump --producao # SUBSTITUI o banco de produção (pede confirmação)
set -euo pipefail

cd "$(dirname "$0")/.."

ARQ="${1:?uso: restore_pg.sh ARQUIVO.dump [--producao]}"
[ -s "$ARQ" ] || { echo "arquivo não existe ou está vazio: $ARQ" >&2; exit 1; }
COMPOSE=(docker compose --env-file .env.prod
  -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.tunnel.yml)
PSQL=("${COMPOSE[@]}" exec -T postgres psql -U poolflux -v ON_ERROR_STOP=1)

if [ "${2:-}" = "--producao" ]; then
  echo "Isto APAGA o banco poolfluxdata e o substitui por $ARQ."
  echo "Pare os serviços que usam o banco antes (worker, webhook, scheduler, onboarding)."
  read -r -p 'Digite RESTAURAR para continuar: ' ok
  [ "$ok" = "RESTAURAR" ] || { echo "cancelado"; exit 1; }
  "${COMPOSE[@]}" exec -T postgres pg_restore -U poolflux -d poolfluxdata --clean --if-exists --no-owner < "$ARQ"
  echo "ok: produção restaurada de $ARQ"
  exit 0
fi

# Padrão: banco separado, sem tocar na produção, e uma conferência das tabelas.
"${PSQL[@]}" -d postgres -c 'drop database if exists poolflux_restore' -c 'create database poolflux_restore' > /dev/null
"${COMPOSE[@]}" exec -T postgres pg_restore -U poolflux -d poolflux_restore --no-owner < "$ARQ"
echo "restaurado em poolflux_restore. Linhas por tabela:"
"${PSQL[@]}" -d poolflux_restore -At -c "
  select 'tenants', count(*) from tenants union all
  select 'clients', count(*) from clients union all
  select 'pools', count(*) from pools union all
  select 'visits', count(*) from visits union all
  select 'charges', count(*) from charges"
echo "Para descartar: docker compose ... exec postgres psql -U poolflux -d postgres -c 'drop database poolflux_restore'"
