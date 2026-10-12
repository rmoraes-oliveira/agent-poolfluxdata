"""Alertas operacionais (Slack e/ou WhatsApp do operador), com controle de repetição no banco."""

import os

import asyncpg
import httpx

from waha_client import send_whatsapp_message

SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL", "")
ALERT_WHATSAPP_ID = os.environ.get("ALERT_WHATSAPP_ID", "")


async def send_ops_alert(db_pool: asyncpg.Pool, key: str, text: str, cooldown_hours: float = 6) -> bool:
    """Envia o alerta no máximo uma vez por `cooldown_hours` para cada `key`. O INSERT ... ON
    CONFLICT decide de forma atômica quem 'ganha' o direito de alertar. Sem canal configurado,
    só registra no log. Devolve True se disparou."""
    async with db_pool.acquire() as conn:
        won = await conn.fetchval(
            """insert into ops_alerts (key, last_sent_at) values ($1, now())
               on conflict (key) do update set last_sent_at = now()
                 where ops_alerts.last_sent_at < now() - make_interval(secs => $2)
               returning key""",
            key, cooldown_hours * 3600,
        )
    if won is None:
        return False

    print(f"ALERTA operacional [{key}]: {text}", flush=True)
    if SLACK_WEBHOOK_URL:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                (await client.post(SLACK_WEBHOOK_URL, json={"text": text})).raise_for_status()
        except Exception as err:  # noqa: BLE001
            print(f"alerta: falha no Slack: {err}", flush=True)
    if ALERT_WHATSAPP_ID:
        try:
            await send_whatsapp_message(ALERT_WHATSAPP_ID, text)
        except Exception as err:  # noqa: BLE001
            print(f"alerta: falha no WhatsApp: {err}", flush=True)
    return True
