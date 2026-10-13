#!/usr/bin/env bash
# Cria o .env.prod com os segredos de infraestrutura gerados ao acaso.
# Não sobrescreve nada que já exista: roda de novo sem medo.
#   scripts/prod-init.sh
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/.env.prod"
[ -f "$OUT" ] || { cp "$ROOT/.env.prod.example" "$OUT"; chmod 600 "$OUT"; echo "criado $OUT"; }

rand() { openssl rand -hex "$1"; }
fill() { # fill CHAVE VALOR — só preenche se a chave estiver vazia
  local key="$1" val="$2"
  if grep -qE "^$key=[[:space:]]*(#.*)?$" "$OUT"; then
    sed -i.bak -E "s#^$key=[[:space:]]*(\#.*)?\$#$key=$val#" "$OUT" && rm -f "$OUT.bak"
    echo "gerado $key"
  fi
}
fill POSTGRES_PASSWORD "$(rand 24)"
fill APP_DB_PASSWORD "$(rand 24)"
fill RABBITMQ_PASSWORD "$(rand 24)"
fill S3_ACCESS_KEY "GK$(rand 12)"
fill S3_SECRET_KEY "$(rand 32)"
fill WAHA_API_KEY "$(rand 32)"
fill WAHA_WEBHOOK_SECRET "$(rand 32)"
fill WAHA_DASHBOARD_PASSWORD "$(rand 16)"
echo
echo "Falta preencher à mão em $OUT: DOMAIN, ACME_EMAIL, OPENAI_API_KEY, GROQ_API_KEY e as chaves do Stripe."
