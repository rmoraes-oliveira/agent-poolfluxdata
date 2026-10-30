"""Liberação automática do teste de quem pede pelo WhatsApp (botão wa.me do site ou resposta à abordagem).

Quem escreve primeiro está consentindo, então não há aprovação manual: cria o tenant em 'trial', liga o
número, marca o lead (e o prospect, se for o caso) como convertido e manda as boas-vindas."""
from __future__ import annotations

import os
import re
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

import asyncpg
from redis.asyncio import Redis

from alerts import send_ops_alert
from waha_client import send_whatsapp_message

TRIAL_DAYS = int(os.environ.get("AUTO_TRIAL_DAYS", "14"))
# Freio contra abuso: o botão é público e sem captcha. Acima disso o pedido fica registrado como lead e
# o operador é avisado para liberar à mão.
DAILY_CAP = int(os.environ.get("AUTO_TRIAL_DAILY_CAP", "40"))
APP_URL = os.environ.get("APP_URL", "https://poolfluxdata.com")
CONSENT_VERSION = "whatsapp-inbound"
ASK_NAME = "Antes de começar: como posso te chamar? Responda só com o seu nome. 🙂"
NAME_TTL_SECONDS = 24 * 3600

WELCOME_BODY = """Você já pode falar comigo por aqui para:
• 📋 Cadastrar clientes e piscinas
• 🧪 Registrar uma visita (pH, cloro, produtos usados)
• 💰 Consultar cobranças pendentes
• 📊 Ver o consumo de produtos de um cliente

Exemplos do que você pode mandar agora:
"Cadastrar cliente João Silva, telefone 11999998888"
"Registrar visita na piscina do João: pH 7.2, cloro 1.5, troquei o filtro"
"Quais cobranças estão pendentes?"

Pode mandar em texto normal ou em áudio, sem formato fixo — eu entendo.

Guia completo com exemplos: {app_url}/tutorial

Bora começar? 🏊"""


def welcome_message(ends_at: datetime, nome: str) -> str:
    until = ends_at.astimezone(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y")
    first = nome.split()[0] if nome.split() else "tudo bem"
    return (f"🎁 Olá, {first}! Liberamos seu acesso de teste ao PoolFlux, sem custo, até {until}.\n\n"
            + WELCOME_BODY.format(app_url=APP_URL))


def display_name(raw_event: dict) -> str:
    """Nome que a pessoa usa no WhatsApp; sem ele, um tratamento neutro."""
    data = (raw_event.get("payload") or {})
    name = ((data.get("_data") or {}).get("notifyName") or data.get("notifyName") or "").strip()
    return name[:120] if len(name) >= 2 else "Técnico"


async def grant_trial(db_pool: asyncpg.Pool, whatsapp_id: str, nome: str, origem: str | None) -> tuple[str, str | None]:
    """Devolve (resultado, tenant_id): 'granted', 'exists' (número já cadastrado) ou 'capped' (limite diário atingido)."""
    async with db_pool.acquire() as conn:
        async with conn.transaction():
            # Dois pedidos simultâneos do mesmo número: o segundo espera e cai em 'exists'.
            await conn.execute("select pg_advisory_xact_lock(hashtext($1))", whatsapp_id)
            if await conn.fetchval("select 1 from tenant_phones where whatsapp_id = $1", whatsapp_id):
                return "exists", None

            today = await conn.fetchval(
                "select count(*) from leads where consent_version = $1 and status = 'convertido' "
                "and created_at > now() - interval '24 hours'", CONSENT_VERSION)
            if today >= DAILY_CAP:
                await conn.execute(
                    """insert into leads (nome, whatsapp_id, origem, consent_version)
                       values ($1, $2, $3, $4) on conflict (whatsapp_id) do nothing""",
                    nome, whatsapp_id, origem, CONSENT_VERSION)
                return "capped", None

            tenant = await conn.fetchrow(
                """insert into tenants (nome, plano, status, activated_at, trial_ends_at, admin_note)
                   values ($1, 'trial', 'ativo', now(), now() + make_interval(days => $2), $3)
                   returning id, trial_ends_at""",
                nome, TRIAL_DAYS, "Teste liberado automaticamente pelo WhatsApp")
            await conn.execute(
                """insert into tenant_phones (tenant_id, whatsapp_id, is_primary, verified_at)
                   values ($1, $2, true, now())""", tenant["id"], whatsapp_id)
            await conn.execute(
                """insert into leads (nome, whatsapp_id, origem, status, tenant_id, consent_version)
                   values ($1, $2, $3, 'convertido', $4, $5)
                   on conflict (whatsapp_id) do update set status = 'convertido', tenant_id = excluded.tenant_id""",
                nome, whatsapp_id, origem, tenant["id"], CONSENT_VERSION)
            # Veio da abordagem fria: sai da fila de respostas pendentes e dos próximos envios.
            await conn.execute(
                "update prospects set handled = true, replied_at = coalesce(replied_at, now()) where whatsapp_id = $1",
                whatsapp_id)
            ends_at = tenant["trial_ends_at"]

    await send_whatsapp_message(whatsapp_id, welcome_message(ends_at, nome))
    await send_whatsapp_message(whatsapp_id, ASK_NAME)
    await send_ops_alert(
        db_pool, f"trial_auto:{whatsapp_id}",
        f"🆕 Teste liberado automaticamente: {nome} ({whatsapp_id.split('@')[0]})"
        + (f" · origem {origem}" if origem else ""), cooldown_hours=24)
    return "granted", str(tenant["id"])


async def handle_trial_request(db_pool: asyncpg.Pool, redis: Redis, body: dict) -> None:
    whatsapp_id = body["whatsapp_id"]
    req = body.get("trial_request") or {}
    nome = display_name(body.get("raw_event") or {})
    result, tenant_id = await grant_trial(db_pool, whatsapp_id, nome, req.get("origem"))
    if tenant_id:
        await redis.set(_name_key(tenant_id), "1", ex=NAME_TTL_SECONDS)
    if result == "capped":
        await send_whatsapp_message(
            whatsapp_id, "Recebi seu pedido de teste! Estamos com muitos pedidos hoje, mas já te chamo por aqui em breve. 🙂")
        await send_ops_alert(
            db_pool, "trial_auto_cap", f"⚠️ Limite diário de testes automáticos ({DAILY_CAP}) atingido. "
            f"Pedido pendente de {nome} ({whatsapp_id.split('@')[0]}) em /admin/funil?aba=interessados.",
            cooldown_hours=6)
    elif result == "exists":
        await send_whatsapp_message(whatsapp_id, "Seu acesso já está liberado. É só mandar a sua mensagem por aqui! 🏊")


# ── "Como posso te chamar?" ──────────────────────────────────────────────────────────────────────────
# Decidido em código e não pelo agente: a primeira resposta depois das boas-vindas é tratada como nome só se
# parecer um nome. O pedido vale uma vez; qualquer outra coisa segue direto para o agente.

_NAME_PREFIX = re.compile(r"^(meu nome e|me chamo|pode me chamar de|pode chamar de|sou o|sou a|aqui e o|aqui e a|eu sou o|eu sou a|eu sou|sou)\s+")
_NOT_NAMES = {
    "oi", "ola", "ok", "sim", "nao", "obrigado", "obrigada", "valeu", "bom", "boa", "dia", "tarde", "noite",
    "ajuda", "teste", "testar", "menu", "cadastrar", "cadastra", "registrar", "registra", "agendar", "agenda",
    "quais", "quanto", "quantos", "como", "quem", "onde", "cobrar", "cobranca", "cobrancas", "visita", "cliente",
}


def _name_key(tenant_id: str) -> str:
    return f"awaiting_name:{tenant_id}"


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def parse_name(text: str | None) -> str | None:
    """O nome dito pela pessoa, ou None se a mensagem não parece um nome (então vai para o agente)."""
    if not text:
        return None
    raw = re.sub(r"[.!,]+$", "", text.strip())
    plain = _plain(raw)
    stripped = _NAME_PREFIX.sub("", plain, count=1)
    explicit = stripped != plain
    if explicit:
        raw = raw[len(raw) - len(stripped):]
    words = raw.split()
    if not 1 <= len(words) <= (4 if explicit else 3):
        return None
    if any(not re.fullmatch(r"[A-Za-zÀ-ÿ'\-]{2,30}", w) for w in words):
        return None
    if not explicit and any(_plain(w) in _NOT_NAMES for w in words):
        return None
    return " ".join(w[:1].upper() + w[1:].lower() if w.islower() or w.isupper() else w for w in words)


async def consume_name_reply(db_pool: asyncpg.Pool, redis: Redis, tenant_id: str, whatsapp_id: str, text: str) -> bool:
    """True se a mensagem era a resposta ao pedido de nome (já tratada: o agente não deve vê-la)."""
    if not await redis.getdel(_name_key(tenant_id)):
        return False
    nome = parse_name(text)
    if nome is None:
        return False
    await db_pool.execute("update tenants set nome = $2 where id = $1", tenant_id, nome)
    await db_pool.execute("update leads set nome = $2 where tenant_id = $1", tenant_id, nome)
    await send_whatsapp_message(
        whatsapp_id, f"Prazer, {nome.split()[0]}! Pode mandar o primeiro cliente ou a primeira visita quando quiser. 🏊")
    return True
