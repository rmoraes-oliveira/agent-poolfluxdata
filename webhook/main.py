import hmac
import json
import os

import aio_pika
import asyncpg
from fastapi import FastAPI, Header, HTTPException, Request

RABBITMQ_URL = os.environ["RABBITMQ_URL"]
DATABASE_URL = os.environ["DATABASE_URL"]
WAHA_WEBHOOK_SECRET = os.environ["WAHA_WEBHOOK_SECRET"]

# Trava de teste manual: quando configurado, IGNORA silenciosamente
# qualquer mensagem que não seja desse número (formato WAHA, ex:
# "5511999998888@c.us") — nem publica na fila, nem gasta processamento
# do worker. Existe só para testes locais com uma sessão WhatsApp
# compartilhada (ex: número pessoal) sem responder a terceiros que
# mandarem mensagem sem querer durante o teste. Deixe vazio/unset para
# voltar ao comportamento normal (qualquer número pode iniciar onboarding).
TEST_MODE_ALLOWED_WHATSAPP_ID = os.environ.get("TEST_MODE_ALLOWED_WHATSAPP_ID")

EXCHANGE_NAME = "waha.messages"

app = FastAPI(title="PoolFluxData Webhook Receiver")


@app.on_event("startup")
async def startup():
    app.state.db_pool = await asyncpg.create_pool(DATABASE_URL, min_size=2, max_size=10)
    app.state.amqp_conn = await aio_pika.connect_robust(RABBITMQ_URL)
    app.state.amqp_channel = await app.state.amqp_conn.channel()
    app.state.exchange = await app.state.amqp_channel.declare_exchange(
        EXCHANGE_NAME, aio_pika.ExchangeType.TOPIC, durable=True
    )


@app.on_event("shutdown")
async def shutdown():
    await app.state.amqp_conn.close()
    await app.state.db_pool.close()


def _verify_secret(provided: str | None):
    if not provided or not hmac.compare_digest(provided, WAHA_WEBHOOK_SECRET):
        raise HTTPException(status_code=401, detail="invalid webhook secret")


async def _resolve_tenant_id(pool: asyncpg.Pool, whatsapp_id: str) -> str | None:
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "select tenant_id from tenant_phones where whatsapp_id = $1",
            whatsapp_id,
        )
        return str(row["tenant_id"]) if row else None


@app.post("/webhook/waha")
async def waha_webhook(
    request: Request,
    x_webhook_secret: str | None = Header(default=None),
):
    _verify_secret(x_webhook_secret)
    payload = await request.json()

    event = payload.get("event")
    if event not in ("message", "message.any"):
        # ack, session.status etc — apenas confirma recebimento, não processa.
        return {"status": "ignored", "event": event}

    data = payload.get("payload", {})

    # "message" já exclui fromMe:true por design do WAHA (mensagens do
    # próprio número conectado). Em produção o técnico nunca é o mesmo
    # número do bot, então isso nunca dispara — mas em dev/teste local
    # com WHATSAPP_HOOK_EVENTS=message.any (necessário para testar com um
    # único número real), essa checagem reproduz o mesmo filtro.
    if event == "message.any" and data.get("fromMe") and not TEST_MODE_ALLOWED_WHATSAPP_ID:
        return {"status": "ignored", "reason": "from_me"}

    whatsapp_id = data.get("from")  # ex: "5511999998888@c.us"
    if not whatsapp_id:
        raise HTTPException(status_code=400, detail="missing 'from' in payload")

    if TEST_MODE_ALLOWED_WHATSAPP_ID and whatsapp_id != TEST_MODE_ALLOWED_WHATSAPP_ID:
        return {"status": "ignored", "reason": "test_mode_whatsapp_id_mismatch"}

    tenant_id = await _resolve_tenant_id(request.app.state.db_pool, whatsapp_id)

    if tenant_id is None:
        # Número não cadastrado — publica em fila separada de onboarding
        # em vez de fila normal do agente, pois não há tenant_id ainda.
        routing_key = "onboarding.unknown"
    else:
        routing_key = f"tenant.{tenant_id}"

    message_body = json.dumps(
        {
            "tenant_id": tenant_id,
            "whatsapp_id": whatsapp_id,
            "raw_event": payload,
        }
    ).encode()

    await request.app.state.exchange.publish(
        aio_pika.Message(
            body=message_body,
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        ),
        routing_key=routing_key,
    )

    return {"status": "queued", "tenant_id": tenant_id}


@app.get("/health")
async def health():
    return {"status": "ok"}
