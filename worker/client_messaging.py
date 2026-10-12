"""Mensagens do assistente para os CLIENTES FINAIS dos técnicos (resumo de visita, link de cobrança).

Padrão desligado (tenants.notify_clients): essas pessoas nunca pediram para receber mensagem do
número do assistente, e se marcarem como spam o número, que atende todos os técnicos, pode ser
bloqueado. Quando o técnico liga, ainda passa por ritmo e tetos diários (outbound.py).
"""

import random

import asyncpg

from outbound import (
    CLIENT_MAX_WAIT_SECONDS,
    pace,
    refund_client_quota,
    reserve_client_quota,
)


async def notifications_enabled(conn: asyncpg.Connection, tenant_id: str) -> bool:
    return bool(await conn.fetchval("select notify_clients from tenants where id = $1", tenant_id))


# Variações de texto: o mesmo texto em volume é um sinal clássico de envio em massa.
_GREETINGS = ("Olá, {name}! 🏊", "Oi, {name}! 🏊", "Olá {name}, tudo bem? 🏊", "{name}, olá! 🏊")
_CLOSINGS = (
    "Qualquer dúvida, fale com seu técnico! 🙂",
    "Se tiver dúvidas, é só falar com seu técnico. 🙂",
    "Dúvidas? Fale com o seu técnico. 🙂",
)
_PAYMENT_LINES = (
    "Você tem uma cobrança de manutenção de piscina no valor de R$ {amount:.2f}.",
    "Segue a cobrança da manutenção da sua piscina: R$ {amount:.2f}.",
    "Sua cobrança de manutenção de piscina é de R$ {amount:.2f}.",
)
_PAYMENT_CTAS = (
    "Pague com segurança pelo link: {link}",
    "Você pode pagar com segurança por aqui: {link}",
    "Link para pagamento seguro: {link}",
)


def greeting(first_name: str, rng=random) -> str:
    return rng.choice(_GREETINGS).format(name=first_name)


def closing(rng=random) -> str:
    return rng.choice(_CLOSINGS)


def payment_link_message(first_name: str, amount: float, link: str, rng=random) -> str:
    return "\n".join([
        greeting(first_name, rng),
        rng.choice(_PAYMENT_LINES).format(amount=amount),
        rng.choice(_PAYMENT_CTAS).format(link=link),
    ])


async def guarded_client_send(redis, conn: asyncpg.Connection, tenant_id: str, send) -> str:
    """Executa `send` (corrotina sem argumentos que faz a(s) chamada(s) ao WAHA) só se o técnico
    ligou as notificações, couber nos tetos do dia e a fila de envio não estiver longa. Devolve:
    'sent', 'disabled', 'limit_daily', 'limit_tenant' ou 'busy'."""
    if not await notifications_enabled(conn, tenant_id):
        return "disabled"
    reason = await reserve_client_quota(redis, tenant_id)
    if reason:
        return reason
    if not await pace(redis, "client", max_wait=CLIENT_MAX_WAIT_SECONDS):
        await refund_client_quota(redis, tenant_id)
        return "busy"
    await send()
    return "sent"
