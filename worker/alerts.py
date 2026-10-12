"""Alertas operacionais (Telegram, Slack e/ou WhatsApp do operador), com controle de repetição no banco."""

import os

import asyncpg
import httpx

from waha_client import send_whatsapp_message

SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL", "")
ALERT_WHATSAPP_ID = os.environ.get("ALERT_WHATSAPP_ID", "")
# Telegram não depende do número de WhatsApp do bot, então avisa mesmo se ele for banido.
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")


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
    if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                (await client.post(
                    f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                    json={"chat_id": TELEGRAM_CHAT_ID, "text": text},
                )).raise_for_status()
        except Exception as err:  # noqa: BLE001
            # Não imprime o erro bruto: a URL da requisição carrega o token do bot.
            print(f"alerta: falha no Telegram ({type(err).__name__})", flush=True)
    if ALERT_WHATSAPP_ID:
        try:
            await send_whatsapp_message(ALERT_WHATSAPP_ID, text)
        except Exception as err:  # noqa: BLE001
            print(f"alerta: falha no WhatsApp: {err}", flush=True)
    return True
