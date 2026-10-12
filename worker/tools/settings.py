import asyncpg
from agno.run.base import RunContext

from confirmation import require_confirmation


async def set_client_notifications(run_context: RunContext, enabled: bool | None = None) -> dict:
    """Turns ON/OFF the assistant's automatic WhatsApp messages to the technician's FINAL clients (visit summary, payment link). Default OFF. enabled omitted = just report the current state. Turning ON needs confirmation (it raises the risk of the shared WhatsApp number being blocked); turning OFF is immediate."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    tenant_id: str = run_context.dependencies["tenant_id"]
    current = bool(await conn.fetchval("select notify_clients from tenants where id = $1", tenant_id))

    if enabled is None or enabled == current:
        return {"notify_clients": current, "changed": False}

    if enabled:
        pending = await require_confirmation(
            run_context,
            "set_client_notifications",
            {"enabled": True},
            "Ativar o envio automático de mensagens do assistente para os SEUS clientes "
            "(resumo de visita e link de cobrança). Atenção: se algum cliente marcar como spam "
            "ou bloquear, o número do assistente, que atende todos os técnicos, pode ser "
            "bloqueado. Sem isso, eu te entrego o texto pronto para você mesmo encaminhar.",
        )
        if pending:
            return pending

    await conn.execute("update tenants set notify_clients = $2 where id = $1", tenant_id, enabled)
    return {"notify_clients": enabled, "changed": True}
