"""Ritmo e tetos das mensagens que o assistente INICIA (sem o destinatário ter acabado de escrever).

O número de WhatsApp é um só para todos os técnicos, e a API é não oficial: rajadas e mensagens
para quem nunca pediu são o que mais leva a bloqueio. Duas "pistas", ambas coordenadas pelo Redis
(workers e scheduler são processos diferentes):

  tech    mensagens proativas ao TÉCNICO (agenda do dia, cobranças atrasadas, avisos). Só espaçadas.
  client  mensagens ao CLIENTE FINAL do técnico (resumo de visita, link de cobrança). Espaçadas
          com intervalo maior e com teto por dia (global e por técnico).

Respostas a quem acabou de escrever não passam por aqui.
"""

import asyncio
import os
import random
import time
from datetime import datetime

# Reserva atômica do próximo horário livre da pista. Devolve o horário (ms) em que a mensagem
# pode sair, ou -1 se a espera passaria de max_wait (aí a mensagem NÃO é enfileirada).
_SLOT_LUA = """
local now = tonumber(ARGV[1])
local gap = tonumber(ARGV[2])
local max_wait = tonumber(ARGV[3])
local nxt = tonumber(redis.call('GET', KEYS[1]) or '0')
local slot = math.max(now, nxt)
if max_wait >= 0 and (slot - now) > max_wait then return -1 end
redis.call('SET', KEYS[1], slot + gap, 'PX', 3600000)
return slot
"""


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


# Intervalo (s) entre mensagens da pista, sorteado a cada mensagem.
GAPS = {
    "tech": (_float("OUTBOUND_TECH_GAP_MIN", 3), _float("OUTBOUND_TECH_GAP_MAX", 8)),
    "client": (_float("OUTBOUND_CLIENT_GAP_MIN", 8), _float("OUTBOUND_CLIENT_GAP_MAX", 20)),
}
CLIENT_MAX_PER_DAY = int(_float("OUTBOUND_CLIENT_MAX_PER_DAY", 300))
CLIENT_MAX_PER_TENANT_DAY = int(_float("OUTBOUND_CLIENT_MAX_PER_TENANT_DAY", 40))
# Quanto uma ferramenta (que está com o técnico esperando) aceita esperar pela vez.
CLIENT_MAX_WAIT_SECONDS = _float("OUTBOUND_CLIENT_MAX_WAIT_SECONDS", 30)


async def pace(redis, lane: str, *, max_wait: float | None = None) -> bool:
    """Espera a vez da pista. True = pode enviar agora. False = a fila está longa demais
    (passaria de max_wait) e nada foi reservado. Sem Redis, envia sem ritmo (fail-open)."""
    if redis is None:
        return True
    gap_min, gap_max = GAPS[lane]
    gap_ms = int(random.uniform(gap_min, gap_max) * 1000)
    now_ms = int(time.time() * 1000)
    wait_ms = -1 if max_wait is None else int(max_wait * 1000)
    try:
        slot = int(await redis.eval(_SLOT_LUA, 1, f"wa:slot:{lane}", now_ms, gap_ms, wait_ms))
    except Exception as err:  # noqa: BLE001 — telemetria/ritmo não pode derrubar o atendimento
        print(f"outbound: Redis indisponível, enviando sem ritmo: {err}", flush=True)
        return True
    if slot < 0:
        return False
    delay = (slot - now_ms) / 1000
    if delay > 0:
        await asyncio.sleep(delay)
    return True


def _day() -> str:
    return datetime.now().strftime("%Y%m%d")


async def reserve_client_quota(redis, tenant_id: str) -> str | None:
    """Conta uma mensagem ao cliente final nos tetos do dia. Devolve None se coube, ou o motivo
    ('limit_daily' = teto global, 'limit_tenant' = teto do técnico). O contador só sobe se coube."""
    if redis is None:
        return None
    day = _day()
    keys = [(f"wa:client:day:{day}", CLIENT_MAX_PER_DAY, "limit_daily"),
            (f"wa:client:tenant:{day}:{tenant_id}", CLIENT_MAX_PER_TENANT_DAY, "limit_tenant")]
    taken: list[str] = []
    try:
        for key, cap, reason in keys:
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, 36 * 3600)
            taken.append(key)
            if count > cap:
                for k in taken:
                    await redis.decr(k)
                return reason
    except Exception as err:  # noqa: BLE001
        print(f"outbound: Redis indisponível, sem teto diário: {err}", flush=True)
    return None


async def refund_client_quota(redis, tenant_id: str) -> None:
    """Devolve a vaga quando a mensagem não saiu (fila longa demais)."""
    if redis is None:
        return
    day = _day()
    try:
        await redis.decr(f"wa:client:day:{day}")
        await redis.decr(f"wa:client:tenant:{day}:{tenant_id}")
    except Exception:  # noqa: BLE001
        pass
