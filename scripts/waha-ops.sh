#!/usr/bin/env bash
# Operação automática do WAHA (ponte com o WhatsApp).
#
#   scripts/waha-ops.sh update [--dry-run]   atualiza para a versão mais nova
#   scripts/waha-ops.sh watch                mantém o serviço de pé
#
# update: descobre a tag latest-AAAA.M.P mais nova no Docker Hub, BAIXA a
#   imagem com o serviço ainda rodando (sem parada), troca a versão fixada no
#   docker-compose.yml, recria só o container do WAHA, espera ele responder e a
#   sessão do WhatsApp voltar. Se não voltar no prazo, REVERTE para a versão
#   anterior sozinho e avisa.
# watch: se o WAHA não responde (2 verificações seguidas) reinicia; se a sessão
#   está STOPPED/FAILED tenta iniciar; se pede QR code, só avisa.
#
# Avisos vão para o log e, se SLACK_WEBHOOK_URL estiver no .env, para o Slack.
# Agendamento: ver scripts/systemd/ e a seção "Atualização automática do WAHA"
# do README.
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
COMPOSE_FILE="${COMPOSE_FILE:-$ROOT/docker-compose.yml}"
# Em produção (WAHA_PROD=1, definido nas unidades systemd) usa a sobreposição
# docker-compose.prod.yml e o .env.prod: sem isso o container seria recriado
# com as chaves de desenvolvimento e a porta 3000 exposta.
PROD_FILE="${WAHA_PROD_COMPOSE:-$ROOT/docker-compose.prod.yml}"
PROD_ENV="${WAHA_PROD_ENV:-$ROOT/.env.prod}"
if [ "${WAHA_PROD:-0}" = 1 ]; then
  ENV_FILE="${ENV_FILE:-$PROD_ENV}"
else
  ENV_FILE="${ENV_FILE:-$ROOT/.env}"
fi
SERVICE="${WAHA_SERVICE:-waha}"
IMAGE_REPO="${WAHA_IMAGE_REPO:-devlikeapro/waha}"
PLATFORM="${WAHA_PLATFORM:-linux/amd64}"      # o compose fixa amd64
BASE_URL="${WAHA_BASE_URL:-http://localhost:3000}"
SESSION="${WAHA_SESSION:-default}"
HEALTH_TIMEOUT="${WAHA_HEALTH_TIMEOUT:-180}"  # segundos para voltar após recriar
STATE_DIR="${WAHA_STATE_DIR:-${TMPDIR:-/tmp}/poolflux-waha}"
BACKUP_DIR="${WAHA_BACKUP_DIR:-$ROOT/.waha-backups}"   # cópias da pasta de sessões
KEEP_BACKUPS="${WAHA_KEEP_BACKUPS:-3}"
mkdir -p "$STATE_DIR"
LOCK_DIR="$STATE_DIR/update.lock"

envval() { [ -f "$ENV_FILE" ] && grep -E "^$1=" "$ENV_FILE" | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//'; }
API_KEY="${WAHA_API_KEY:-$(envval WAHA_API_KEY)}"; API_KEY="${API_KEY:-dev-local-key}"
SLACK_URL="${SLACK_WEBHOOK_URL:-$(envval SLACK_WEBHOOK_URL)}"

dc() {
  if [ "${WAHA_PROD:-0}" = 1 ]; then
    docker compose --env-file "$PROD_ENV" -f "$COMPOSE_FILE" -f "$PROD_FILE" "$@"
  else
    docker compose -f "$COMPOSE_FILE" "$@"
  fi
}
log() { printf '%s [waha-ops] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }

# notify <chave-de-dedup|-> <mensagem>: log + Slack (no máx. 1x/hora por chave).
notify() {
  local key="$1"; shift; local msg="$*"
  log "$msg"
  [ -z "$SLACK_URL" ] && return 0
  if [ "$key" != "-" ]; then
    local f="$STATE_DIR/notified.$key" now; now=$(date +%s)
    if [ -f "$f" ] && [ $((now - $(cat "$f"))) -lt 3600 ]; then return 0; fi
    echo "$now" > "$f"
  fi
  local text; text=$(printf '%s' "WAHA: $msg" | tr -d '"\\')
  curl -fsS -m 10 -X POST -H 'Content-type: application/json' \
    --data "{\"text\":\"$text\"}" "$SLACK_URL" >/dev/null 2>&1 || true
}

api() { curl -fsS -m 8 -H "X-Api-Key: $API_KEY" "$@"; }
http_ok() { api "$BASE_URL/ping" >/dev/null 2>&1; }
session_status() {
  api "$BASE_URL/api/sessions/$SESSION" 2>/dev/null \
    | python3 -c 'import sys,json; print(json.load(sys.stdin).get("status",""))' 2>/dev/null
}
current_tag() { grep -E "image: *$IMAGE_REPO:" "$COMPOSE_FILE" | head -1 | sed -E "s#.*$IMAGE_REPO:([^ ]+).*#\1#"; }

latest_tag() {
  curl -fsS -m 20 "https://hub.docker.com/v2/repositories/$IMAGE_REPO/tags?page_size=100&name=latest-20" 2>/dev/null \
    | python3 -c '
import sys, json, re
tags = [t["name"] for t in json.load(sys.stdin).get("results", [])]
vs = [(tuple(map(int, m.groups())), t) for t in tags
      if (m := re.fullmatch(r"latest-(\d{4})\.(\d+)\.(\d+)", t))]
print(max(vs)[1] if vs else "")' 2>/dev/null
}

# wait_ready <esperado>: espera o /ping e, se havia sessão WORKING antes,
# espera ela voltar a WORKING.
wait_ready() {
  local expect="$1" waited=0
  while [ "$waited" -lt "$HEALTH_TIMEOUT" ]; do
    if http_ok; then
      if [ "$expect" != "WORKING" ] || [ "$(session_status)" = "WORKING" ]; then return 0; fi
    fi
    sleep 5; waited=$((waited + 5))
  done
  return 1
}

set_tag() { # set_tag <tag>  (sed -i.bak funciona igual no macOS e no Linux)
  sed -i.bak -E "s#(image: *$IMAGE_REPO:)[^ ]+#\1$1#" "$COMPOSE_FILE" && rm -f "$COMPOSE_FILE.bak"
}

# --- cópia da pasta de sessões (autenticação do WhatsApp) -------------------
# Voltar para uma versão mais antiga pode corromper a sessão salva (confirmado
# em teste: a sessão passou a pedir QR code de novo). Por isso a pasta é copiada
# com o container PARADO antes de trocar a versão e restaurada na reversão.
sessions_volume() {
  docker inspect -f '{{range .Mounts}}{{if eq .Destination "/app/.sessions"}}{{.Name}}{{end}}{{end}}' \
    "$(dc ps -aq "$SERVICE" 2>/dev/null | head -1)" 2>/dev/null
}
backup_sessions() { # backup_sessions <tag>
  local vol; vol=$(sessions_volume); [ -z "$vol" ] && return 1
  mkdir -p "$BACKUP_DIR"
  docker run --rm -v "$vol":/data:ro -v "$BACKUP_DIR":/backup alpine \
    tar czf "/backup/sessions-$1.tgz" -C /data . >/dev/null 2>&1 || return 1
  # mantém só as N cópias mais recentes
  ls -1t "$BACKUP_DIR"/sessions-*.tgz 2>/dev/null | tail -n +$((KEEP_BACKUPS + 1)) | xargs rm -f 2>/dev/null || true
}
restore_sessions() { # restore_sessions <tag>
  local vol; vol=$(sessions_volume); [ -z "$vol" ] && return 1
  [ -f "$BACKUP_DIR/sessions-$1.tgz" ] || return 1
  docker run --rm -v "$vol":/data -v "$BACKUP_DIR":/backup:ro alpine \
    sh -c "find /data -mindepth 1 -delete && tar xzf /backup/sessions-$1.tgz -C /data" >/dev/null 2>&1
}

cmd_update() {
  local dry=0; [ "${1:-}" = "--dry-run" ] && dry=1
  if ! mkdir "$LOCK_DIR" 2>/dev/null; then
    # trava de uma execução que morreu (queda de energia, kill)? retoma.
    local owner; owner=$(cat "$LOCK_DIR/pid" 2>/dev/null || true)
    if [ -n "$owner" ] && kill -0 "$owner" 2>/dev/null; then
      log "outra atualização em andamento (pid $owner), saindo"; return 0
    fi
    log "trava antiga sem processo vivo; retomando"
    rm -rf "$LOCK_DIR"; mkdir "$LOCK_DIR" || return 1
  fi
  echo $$ > "$LOCK_DIR/pid"
  trap 'rm -rf "$LOCK_DIR"' EXIT

  local cur new; cur=$(current_tag); new="${WAHA_FORCE_TAG:-$(latest_tag)}"
  if [ -z "$new" ]; then log "não consegui consultar o Docker Hub; nada a fazer"; return 0; fi
  if [ -z "${WAHA_FORCE_TAG:-}" ]; then   # WAHA_FORCE_TAG existe só para testes
    if [ "$cur" = "$new" ] || [ "$(printf '%s\n%s\n' "$cur" "$new" | sort -V | tail -1)" = "$cur" ]; then
      log "já está na versão mais nova ($cur)"; return 0
    fi
  fi
  log "atualização disponível: $cur -> $new"
  [ "$dry" = 1 ] && { log "(dry-run) nada foi alterado"; return 0; }

  # 1) baixa com o serviço rodando — sem parada
  if ! docker pull --platform "$PLATFORM" "$IMAGE_REPO:$new" >/dev/null 2>&1; then
    notify update-pull "falha ao baixar $IMAGE_REPO:$new; mantive $cur (nada foi alterado)"; return 1
  fi

  local before; before=$(session_status)
  # 2) para o WAHA, copia a pasta de sessões, troca a versão e recria
  dc stop "$SERVICE" >/dev/null 2>&1
  if ! backup_sessions "$cur"; then
    dc up -d --no-deps "$SERVICE" >/dev/null 2>&1
    notify update-backup "não consegui copiar a pasta de sessões; mantive $cur (nada foi alterado)"; return 1
  fi
  set_tag "$new"
  log "recriando $SERVICE com $new (sessão antes: ${before:-nenhuma})"
  dc up -d --no-deps "$SERVICE" >/dev/null 2>&1

  # 3) valida; se falhar, reverte
  if wait_ready "$before"; then
    notify - "atualizado de $cur para $new e funcionando (sessão: $(session_status || true))"
    return 0
  fi
  log "não voltou em ${HEALTH_TIMEOUT}s — revertendo para $cur (restaurando as sessões)"
  dc stop "$SERVICE" >/dev/null 2>&1
  restore_sessions "$cur" || log "AVISO: não consegui restaurar a cópia das sessões"
  set_tag "$cur"
  dc up -d --no-deps "$SERVICE" >/dev/null 2>&1
  if wait_ready "$before"; then
    notify - "FALHA ao atualizar para $new; REVERTI para $cur e o serviço voltou ao normal"
  else
    notify - "FALHA ao atualizar para $new e a reversão para $cur NÃO restabeleceu o serviço — verifique manualmente"
  fi
  return 1
}

cmd_watch() {
  local fails="$STATE_DIR/watch.fails" n=0
  [ -f "$fails" ] && n=$(cat "$fails")
  if ! http_ok; then
    n=$((n + 1)); echo "$n" > "$fails"
    log "WAHA não respondeu ($n/2)"
    if [ "$n" -ge 2 ]; then
      notify watch-down "WAHA fora do ar; reiniciando o container"
      dc up -d --no-deps "$SERVICE" >/dev/null 2>&1
      docker restart "$(dc ps -q "$SERVICE" 2>/dev/null)" >/dev/null 2>&1 || true
      echo 0 > "$fails"
    fi
    return 0
  fi
  echo 0 > "$fails"

  case "$(session_status)" in
    ""|WORKING|STARTING) ;;                      # sem sessão, ok ou iniciando
    STOPPED|FAILED)
      notify watch-session "sessão $SESSION estava $(session_status); iniciando"
      api -X POST "$BASE_URL/api/sessions/$SESSION/start" >/dev/null 2>&1 || true ;;
    SCAN_QR_CODE)
      notify watch-qr "sessão $SESSION pede QR code — é preciso escanear de novo no dashboard" ;;
  esac
}

main() {
  case "${1:-}" in
    update) shift; cmd_update "$@" ;;
    watch)  cmd_watch ;;
    *) echo "uso: $0 update [--dry-run] | watch" >&2; exit 2 ;;
  esac
}
# só executa quando chamado direto (permite "source" nos testes)
if [ "${BASH_SOURCE[0]:-$0}" = "$0" ]; then main "$@"; fi
