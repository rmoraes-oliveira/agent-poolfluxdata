import asyncio
import hmac
import json
import os
import urllib.request

import aio_pika
import asyncpg
from fastapi import FastAPI, Header, HTTPException, Request

from optout import is_opt_out
from trial_request import is_trial_request, trial_origin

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

# Alerta quando a sessão do WhatsApp cai (FAILED/STOPPED/SCAN_QR_CODE). Mesmos canais do worker (Slack e/ou
# Telegram); sem nenhum configurado, só vai para o log.
SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL", "")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
SESSION_DOWN = {"FAILED", "STOPPED", "SCAN_QR_CODE"}

EXCHANGE_NAME = "waha.messages"

app = FastAPI(title="PoolFlux Webhook Receiver")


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


def _post_json(url: str, body: dict) -> None:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=10).read()


async def _alert_session_down(pool: asyncpg.Pool, status: str) -> None:
    """Avisa uma vez por hora para cada estado. Nunca derruba o webhook."""
    try:
        won = await pool.fetchval(
            """insert into ops_alerts (key, last_sent_at) values ($1, now())
               on conflict (key) do update set last_sent_at = now()
                 where ops_alerts.last_sent_at < now() - interval '1 hour'
               returning key""",
            f"wa_session_{status.lower()}",
        )
        if won is None:
            return
        text = (f"🚨 PoolFlux: a sessão do WhatsApp mudou para {status}. O assistente não recebe nem envia mensagens "
                "até reconectar (dashboard do WAHA: reiniciar a sessão e escanear o QR).")
        print(f"ALERTA operacional [wa_session_{status.lower()}]: {text}", flush=True)
        if SLACK_WEBHOOK_URL:
            await asyncio.to_thread(_post_json, SLACK_WEBHOOK_URL, {"text": text})
        if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
            await asyncio.to_thread(
                _post_json, f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                {"chat_id": TELEGRAM_CHAT_ID, "text": text},
            )
    except Exception as err:  # noqa: BLE001
        print(f"falha ao alertar queda de sessão: {err}", flush=True)


def _verify_secret(provided: str | None):
    if not provided or not hmac.compare_digest(provided, WAHA_WEBHOOK_SECRET):
        raise HTTPException(status_code=401, detail="invalid webhook secret")


def _short_msg_id(raw_id: str | None) -> str | None:
    """O evento de envio traz "true_<numero>@c.us_<ID>" e o de confirmação traz
    "true_<lid>@lid_<ID>": só o ID final é igual nos dois, então o casamento é por ele."""
    if not raw_id or "_" not in raw_id:
        return None
    return raw_id.rsplit("_", 1)[-1] or None


async def _record_outbound(pool: asyncpg.Pool, data: dict) -> None:
    """Registra uma mensagem enviada pelo assistente (rastreio de entrega, painel e alerta de
    bloqueio). 'cold' = o destinatário não escreveu para o número nas últimas 24 h. Nunca
    derruba o webhook: telemetria é secundária."""
    msg_id = ((data.get("_data") or {}).get("key") or {}).get("id") or _short_msg_id(data.get("id"))
    chat_id = data.get("from")  # em mensagens fromMe, "from" é o chat de destino
    if not msg_id or not chat_id:
        return
    # Grupos e Status não têm confirmação de entrega por destinatário: não entram na saúde do número.
    if not (chat_id.endswith("@c.us") or chat_id.endswith("@lid")):
        return
    try:
        await pool.execute(
            """insert into wa_outbound (msg_id, chat_id, cold)
               values ($1, $2, not wrote_recently($2))
               on conflict (msg_id) do nothing""",
            msg_id, chat_id,
        )
    except Exception as err:  # noqa: BLE001
        print(f"falha ao registrar envio: {err}", flush=True)


async def _record_ack(pool: asyncpg.Pool, data: dict) -> None:
    """Atualiza a confirmação de uma mensagem enviada: 1 servidor, 2 entregue, 3 lida, -1 erro."""
    msg_id = _short_msg_id(data.get("id"))
    ack = data.get("ack")
    if not msg_id or not isinstance(ack, int):
        return
    try:
        await pool.execute(
            """update wa_outbound
               set ack = greatest(ack, $2),
                   delivered_at = case when $2 >= 2 and delivered_at is null then now() else delivered_at end,
                   read_at      = case when $2 >= 3 and read_at is null then now() else read_at end,
                   errored_at   = case when $2 < 0 and errored_at is null then now() else errored_at end
               where msg_id = $1""",
            msg_id, ack,
        )
    except Exception as err:  # noqa: BLE001
        print(f"falha ao registrar confirmação: {err}", flush=True)


def _normalize_lid_sender(data: dict) -> None:
    """O engine NOWEB entrega o remetente como "<lid>@lid" (identificador
    interno do WhatsApp), não como telefone. O telefone real vem em
    _data.key.remoteJidAlt ("5511...@s.whatsapp.net"). tenant_phones e o resto
    do pipeline usam o formato "5511...@c.us", então reescrevemos `from` aqui,
    antes de resolver o tenant. Sem o alt (ex: grupos), `from` fica como veio."""
    sender = data.get("from")
    if not sender or not sender.endswith("@lid"):
        return
    alt = ((data.get("_data") or {}).get("key") or {}).get("remoteJidAlt")
    if alt and alt.endswith("@s.whatsapp.net"):
        data["from"] = alt.removesuffix("@s.whatsapp.net") + "@c.us"


async def _resolve_tenant_id(pool: asyncpg.Pool, whatsapp_id: str) -> str | None:
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "select tenant_id from tenant_phones where whatsapp_id = $1",
            whatsapp_id,
        )
        return str(row["tenant_id"]) if row else None


async def _record_prospect_reply(pool: asyncpg.Pool, whatsapp_id: str, data: dict) -> bool:
    """Se o número é de um prospect (abordagem fria) e NÃO é técnico, guarda a resposta e devolve
    True: o agente não deve responder. Falha de banco devolve False só depois de logar — nesse caso
    o fluxo normal segue (o mesmo comportamento de antes desta tabela)."""
    try:
        row = await pool.fetchrow(
            """update prospects
               set replied_at = now(), reply_count = reply_count + 1, last_reply = $2,
                   opted_out_at = case when $3 then coalesce(opted_out_at, now()) else opted_out_at end,
                   opt_out_source = case when $3 and opted_out_at is null then 'auto' else opt_out_source end,
                   handled = handled or ($3 and opted_out_at is null)
               where whatsapp_id = $1
               returning whatsapp_id""",
            whatsapp_id, (data.get("body") or "")[:500] or "[mídia]", is_opt_out(data.get("body")),
        )
        return row is not None
    except Exception as err:  # noqa: BLE001
        print(f"falha ao checar prospect: {err}", flush=True)
        return False


@app.post("/webhook/waha")
async def waha_webhook(
    request: Request,
    x_webhook_secret: str | None = Header(default=None),
):
    _verify_secret(x_webhook_secret)
    payload = await request.json()

    event = payload.get("event")
    if event == "message.ack":
        await _record_ack(request.app.state.db_pool, payload.get("payload", {}))
        return {"status": "ack_recorded"}

    if event == "session.status":
        status = str((payload.get("payload") or {}).get("status") or "")
        if status in SESSION_DOWN:
            await _alert_session_down(request.app.state.db_pool, status)
        return {"status": "ignored", "event": event}

    if event not in ("message", "message.any"):
        # session.status etc — apenas confirma recebimento, não processa.
        return {"status": "ignored", "event": event}

    data = payload.get("payload", {})

    # Mensagem que o próprio bot enviou pela API (source == "api") volta como
    # message.any com fromMe=true. Sem este corte, no modo de teste (que deixa
    # fromMe passar) cada resposta do agente vira uma nova entrada e o bot
    # conversa consigo mesmo em loop.
    if data.get("fromMe") and data.get("source") == "api":
        await _record_outbound(request.app.state.db_pool, data)
        return {"status": "ignored", "reason": "sent_by_api"}

    _normalize_lid_sender(data)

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

    # Pedido de teste (botão wa.me do site ou resposta à abordagem): vale mesmo para prospect, e o worker
    # libera o acesso na hora.
    trial_request = None
    if tenant_id is None and is_trial_request(data.get("body")):
        trial_request = {"origem": trial_origin(data.get("body"))}

    # Prospect = alguém que recebeu abordagem fria do próprio número. Só vale se ainda não for técnico.
    if tenant_id is None and trial_request is None and await _record_prospect_reply(request.app.state.db_pool, whatsapp_id, data):
        return {"status": "ignored", "reason": "prospect"}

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
            "trial_request": trial_request,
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
