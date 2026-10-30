import asyncio
import json
import os
import time

import aio_pika
import asyncpg
import httpx
from redis.asyncio import Redis

from agent import handle_message
from media import (
    AttachmentTooLargeError,
    download_and_store_media,
    download_and_transcribe_audio,
    GROQ_WHISPER_MODEL,
    ensure_bucket,
)
from waha_client import send_whatsapp_file, send_whatsapp_image, send_whatsapp_message
from signup import consume_name_reply, handle_trial_request
from usage import record_failure, record_usage

RABBITMQ_URL = os.environ["RABBITMQ_URL"]
DATABASE_URL = os.environ["DATABASE_URL"]
REDIS_URL = os.environ["REDIS_URL"]
ONBOARDING_URL = os.environ.get("ONBOARDING_URL", "https://poolfluxdata.com/assinar")

# Canais de alerta operacional — hoje só "mensagem caiu na DLQ após
# esgotar retries". Slack é o canal preferido quando configurado
# (SLACK_WEBHOOK_URL); WhatsApp (ALERT_WHATSAPP_ID) é o fallback; sem
# nenhum dos dois, o alerta só vai para o log. Ambos podem coexistir.
SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL")
ALERT_WHATSAPP_ID = os.environ.get("ALERT_WHATSAPP_ID")

# Agrupamento de alertas: um tenant com erro recorrente (ex: bug numa
# tool que sempre falha para os dados dele) não deve gerar um alerta por
# mensagem — silencia alertas repetidos do mesmo tenant dentro desta
# janela, contando quantos foram suprimidos para o próximo alerta reportar.
DLQ_ALERT_DEDUP_WINDOW_SECONDS = 15 * 60

EXCHANGE_NAME = "waha.messages"
QUEUE_NAME = "agent.inbox"

# Com 1k+ tenants, uma fila por tenant não escala em número de filas
# declaradas no RabbitMQ. Em vez disso: uma fila única com "tenant.#"
# como binding, prefetch baixo por worker, e o ORDENAMENTO por conversa
# é garantido no nível da aplicação (lock por tenant_id no Redis) e não
# pela topologia da fila. Se for necessário paralelismo por partição,
# usar N filas fixas (ex: hash(tenant_id) % 8) em vez de 1 por tenant.
PREFETCH_COUNT = 10

# Fotos enviadas pelo técnico antes do comando "registrar visita" ficam
# armazenadas aqui (buffer por conversa), até serem consumidas pela tool
# register_visit ou expirarem.
PENDING_MEDIA_TTL_SECONDS = 30 * 60

# Rate limit por tenant: evita que um único tenant consuma toda a
# capacidade de chamadas ao LLM (custo + latência para os outros 1k+
# tenants). Sliding window exata via Redis sorted set (ver
# _check_tenant_rate_limit) — sem o efeito de janela fixa (ex: 2x o
# limite passando na borda entre duas janelas).
TENANT_RATE_LIMIT_WINDOW_SECONDS = 60
TENANT_RATE_LIMIT_MAX_MESSAGES = 20

# Retry com backoff exponencial para falhas transitórias (timeout de API
# externa, erro de rede etc) antes de desistir e deixar a mensagem cair na
# DLQ. Backoff: 1s, 2s, 4s.
MAX_PROCESSING_ATTEMPTS = 3
RETRY_BACKOFF_BASE_SECONDS = 1


def _pending_media_key(tenant_id: str, whatsapp_id: str) -> str:
    return f"pending_media:{tenant_id}:{whatsapp_id}"


# Lua script avaliado no servidor Redis: remove entradas fora da janela,
# conta o que sobrou e só adiciona o novo membro se ainda houver espaço —
# tudo em uma única operação atômica. Um pipeline comum (mesmo com
# transaction=True) NÃO seria atômico o suficiente aqui: entre o pipeline
# que conta e o pipeline que adiciona, chamadas concorrentes de outros
# workers poderiam todas ler a contagem antiga e todas passar do limite
# (confirmado por teste: 20 chamadas simultâneas todas passavam sem o
# Lua script). EVAL roda como uma unidade indivisível no Redis, então
# resolve isso mesmo com múltiplos workers batendo na mesma key.
_RATE_LIMIT_SCRIPT = """
local key = KEYS[1]
local window_start_ms = tonumber(ARGV[1])
local now_ms = tonumber(ARGV[2])
local max_messages = tonumber(ARGV[3])
local window_seconds = tonumber(ARGV[4])
local member = ARGV[5]

redis.call('ZREMRANGEBYSCORE', key, 0, window_start_ms)
local count = redis.call('ZCARD', key)

if count >= max_messages then
    return 0
end

redis.call('ZADD', key, now_ms, member)
redis.call('EXPIRE', key, window_seconds)
return 1
"""


async def _check_tenant_rate_limit(redis: Redis, tenant_id: str) -> bool:
    """Sliding window exata via Redis sorted set, com a lógica inteira
    (remover velhos, contar, decidir, adicionar) rodando atomicamente no
    servidor via Lua script (ver _RATE_LIMIT_SCRIPT) — necessário porque
    múltiplos workers processam mensagens concorrentemente e uma
    sequência de comandos separados (mesmo em pipeline) permite que todos
    leiam a contagem antes de qualquer um escrever, estourando o limite.

    Retorna True se dentro do limite, False se excedeu (a mensagem atual
    NÃO é contabilizada quando excede — evita que o tenant fique preso
    incrementando o contador indefinidamente enquanto está bloqueado).
    """
    key = f"rate_limit:tenant:{tenant_id}"
    now_ms = time.time() * 1000
    window_start_ms = now_ms - TENANT_RATE_LIMIT_WINDOW_SECONDS * 1000
    # member único evita colisão caso duas mensagens do mesmo tenant
    # cheguem no mesmo milissegundo.
    member = f"{now_ms}:{os.urandom(4).hex()}"

    allowed = await redis.eval(
        _RATE_LIMIT_SCRIPT,
        1,
        key,
        window_start_ms,
        now_ms,
        TENANT_RATE_LIMIT_MAX_MESSAGES,
        TENANT_RATE_LIMIT_WINDOW_SECONDS,
        member,
    )
    return bool(allowed)


# Tipos de anexo tratados como "anexo de visita" (empilhados no buffer e
# associados à próxima visita registrada, igual às fotos). Cada entrada é
# (prefixo do mimetype, emoji, nome amigável usado na confirmação).
_ATTACHMENT_MEDIA_TYPES = [
    ("image/", "📸", "Foto"),
    ("application/", "📄", "Documento"),
    ("video/", "🎥", "Vídeo"),
]


async def _handle_incoming_media(
    redis: Redis, tenant_id: str, whatsapp_id: str, event_payload: dict,
    audio_usage: list[float] | None = None,
) -> tuple[bool, str]:
    """Se a mensagem recebida contém mídia, trata de acordo com o tipo.

    Retorna (should_continue, text):
    - (True, texto_original) quando não há mídia — segue o fluxo normal.
    - (True, transcrição) para áudio — a transcrição substitui o texto
      original e segue o fluxo normal (permite comandos por voz).
    - (False, "") para foto/documento/vídeo (empilhado no buffer de
      anexos da visita) ou qualquer tipo não reconhecido — a mensagem
      termina aqui, não segue para o agente.
    """
    if not event_payload.get("hasMedia"):
        return True, event_payload.get("body", "")

    media = event_payload.get("media") or {}
    media_url = media.get("url")
    mimetype = media.get("mimetype", "")

    if not media_url:
        return False, ""

    if mimetype.startswith("audio/"):
        transcription, seconds = await download_and_transcribe_audio(media_url)
        if audio_usage is not None:
            audio_usage.append(seconds)
        return True, transcription

    for prefix, emoji, label in _ATTACHMENT_MEDIA_TYPES:
        if not mimetype.startswith(prefix):
            continue

        try:
            stored_key = await download_and_store_media(media_url, tenant_id)
        except AttachmentTooLargeError:
            await send_whatsapp_message(
                whatsapp_id,
                f"⚠️ {label} muito grande — não consegui processar. "
                "Tente um arquivo menor.",
            )
            return False, ""

        # Guarda a key do storage junto do mimetype (JSON), não só a key
        # crua — ao reenviar o anexo ao cliente (register_visit), o
        # agente precisa saber se é imagem (sendImage, preview inline) ou
        # documento/vídeo (sendFile) sem precisar adivinhar pela extensão.
        buffer_entry = json.dumps({"key": stored_key, "mimetype": mimetype})
        key = _pending_media_key(tenant_id, whatsapp_id)
        await redis.rpush(key, buffer_entry)
        await redis.expire(key, PENDING_MEDIA_TTL_SECONDS)

        caption = event_payload.get("body") or ""
        ack = f"{emoji} {label} recebido!" + (f' ("{caption}")' if caption else "")
        ack += " Vou anexar na próxima visita que você registrar."
        await send_whatsapp_message(whatsapp_id, ack)
        return False, ""

    # Tipo não reconhecido (ex: sticker, contato, localização) — ignora.
    return False, ""


async def _process_message_body(
    body: dict,
    db_pool: asyncpg.Pool,
    redis: Redis,
):
    tenant_id = body.get("tenant_id")
    whatsapp_id = body["whatsapp_id"]
    raw_event = body["raw_event"]

    if tenant_id is None and body.get("trial_request") is not None:
        await handle_trial_request(db_pool, redis, body)
        return

    if tenant_id is None:
        # Número desconhecido tentando falar com o agente diretamente
        # (sem ter passado pelo onboarding ainda).
        reply = (
            f"Olá! Não encontrei seu cadastro. Para começar a usar o "
            f"PoolFlux, acesse {ONBOARDING_URL} e assine o serviço."
        )
        await send_whatsapp_message(whatsapp_id, reply)
        return

    async with db_pool.acquire() as status_conn:
        tenant_row = await status_conn.fetchrow(
            "select status, plano from tenants where id = $1", tenant_id
        )
    tenant_status = tenant_row["status"] if tenant_row else None
    is_trial = bool(tenant_row) and tenant_row["plano"] == "trial"

    if tenant_status != "ativo":
        # Cadastro em andamento (aguardando confirmação de OTP ou
        # pagamento) — o agente ainda não deve responder normalmente.
        reply = {
            "pending_verification": (
                "Seu número ainda não foi confirmado. Volte à página de "
                "cadastro para inserir o código enviado."
            ),
            "pending_payment": (
                "Seu cadastro está quase pronto! Falta confirmar o "
                "pagamento da assinatura para liberar o agente."
            ),
            "suspenso": (
                f"Seu período de teste do PoolFlux terminou. Seus clientes e "
                f"visitas ficam guardados. Para continuar, assine em {ONBOARDING_URL} "
                f"(com este mesmo número de WhatsApp)."
                if is_trial
                else "Sua assinatura está suspensa. Acesse sua conta para regularizar."
            ),
            "cancelado": f"Sua assinatura foi cancelada. Para reativar, acesse {ONBOARDING_URL}.",
        }.get(tenant_status, "Sua conta ainda não está ativa.")
        await send_whatsapp_message(whatsapp_id, reply)
        return

    if not await _check_tenant_rate_limit(redis, tenant_id):
        await send_whatsapp_message(
            whatsapp_id,
            "Você está enviando mensagens rápido demais! Aguarde um "
            "minuto e tente novamente.",
        )
        return

    event_payload = raw_event.get("payload", {})

    # Lock simples por tenant_id para preservar ordem de processamento
    # de mensagens da mesma conversa mesmo com múltiplos workers.
    lock_key = f"lock:tenant:{tenant_id}"
    async with redis.lock(lock_key, timeout=30):
        audio_usage: list[float] = []
        should_continue, text = await _handle_incoming_media(
            redis, tenant_id, whatsapp_id, event_payload, audio_usage
        )
        if not should_continue:
            # Era mídia tratada dentro da função (foto empilhada, ou
            # tipo não suportado) — não segue para o agente.
            return

        if await consume_name_reply(db_pool, redis, tenant_id, whatsapp_id, text):
            return

        async with db_pool.acquire() as conn:
            # set_config(..., true) é transaction-scoped (is_local) — as
            # RLS policies e as tools do agente (current_setting em
            # worker/agent.py) dependem desse valor sobreviver por todo o
            # processamento da mensagem, não só pelo próximo statement.
            # Precisa estar dentro da mesma transação do set_config até o
            # fim, senão current_setting volta a "" no meio do caminho.
            async with conn.transaction():
                await conn.execute(
                    "select set_config('app.tenant_id', $1, true)", tenant_id
                )
                await conn.execute(
                    """insert into messages (tenant_id, whatsapp_id, direction, content, metadata)
                       values ($1, $2, 'in', $3, $4)""",
                    tenant_id, whatsapp_id, text, json.dumps(raw_event),
                )

                # Custo da transcrição (Groq): fica em llm_usage para o saldo estimado do painel.
                for seconds in audio_usage:
                    await record_usage(
                        conn, tenant_id, kind="transcription", model=GROQ_WHISPER_MODEL, audio_seconds=seconds
                    )

                reply = await handle_message(
                    conn=conn,
                    redis=redis,
                    tenant_id=tenant_id,
                    whatsapp_id=whatsapp_id,
                    text=text,
                    pending_media_key=_pending_media_key(tenant_id, whatsapp_id),
                    send_whatsapp_message=send_whatsapp_message,
                    send_whatsapp_image=send_whatsapp_image,
                    send_whatsapp_file=send_whatsapp_file,
                )

                await conn.execute(
                    """insert into messages (tenant_id, whatsapp_id, direction, content)
                       values ($1, $2, 'out', $3)""",
                    tenant_id, whatsapp_id, reply,
                )

    await send_whatsapp_message(whatsapp_id, reply)


async def _send_slack_alert(text: str):
    async with httpx.AsyncClient() as client:
        resp = await client.post(SLACK_WEBHOOK_URL, json={"text": text}, timeout=10.0)
        resp.raise_for_status()


async def _should_send_dlq_alert(redis: Redis, tenant_id: str | None) -> tuple[bool, int]:
    """Dedup: no máximo um alerta por tenant a cada
    DLQ_ALERT_DEDUP_WINDOW_SECONDS. Retorna (deve_alertar,
    suprimidos_desde_o_alerta_anterior) — o segundo valor só é
    significativo quando deve_alertar é True (conta quantas ocorrências
    foram silenciadas desde o último alerta enviado para esse tenant).

    Usa NX (só seta se a key não existir) para decidir atomicamente quem
    "ganha o direito" de alertar, e um contador separado para os que
    chegaram depois e foram suprimidos — sem isso, duas falhas quase
    simultâneas do mesmo tenant poderiam ambas passar pelo dedup.
    """
    if tenant_id is None:
        # Sem tenant identificado (ex: número desconhecido) — não há uma
        # chave sensata para deduplicar, sempre alerta.
        return True, 0

    dedup_key = f"dlq_alert_dedup:{tenant_id}"
    # Sem TTL próprio, de propósito: precisa sobreviver ao dedup_key (que
    # expira em DLQ_ALERT_DEDUP_WINDOW_SECONDS) para que o próximo alerta
    # ainda consiga ler a contagem via getdel. Como só é escrita quando há
    # supressão e sempre lida+apagada no próximo "won", não acumula.
    suppressed_key = f"dlq_alert_suppressed:{tenant_id}"

    won = await redis.set(dedup_key, "1", nx=True, ex=DLQ_ALERT_DEDUP_WINDOW_SECONDS)
    if won:
        # Ganhou o direito de alertar agora — coleta quantas ocorrências
        # foram suprimidas desde o alerta anterior (getdel é atômico:
        # lê e apaga em uma operação, evitando contar de novo).
        previously_suppressed = await redis.getdel(suppressed_key)
        return True, int(previously_suppressed or 0)

    return False, await redis.incr(suppressed_key)


async def _send_dlq_alert(
    redis: Redis, tenant_id: str | None, whatsapp_id: str, error: Exception
):
    should_alert, previously_suppressed = await _should_send_dlq_alert(redis, tenant_id)
    if not should_alert:
        print(
            f"DLQ: alerta suprimido (dedup) para tenant_id={tenant_id}, "
            f"whatsapp_id={whatsapp_id}, erro={error}"
        )
        return

    text = (
        f"⚠️ PoolFlux: mensagem caiu na DLQ após "
        f"{MAX_PROCESSING_ATTEMPTS} tentativas.\n"
        f"tenant_id: {tenant_id}\nwhatsapp_id: {whatsapp_id}\nerro: {error}"
    )
    if previously_suppressed:
        text += (
            f"\n(+{previously_suppressed} ocorrência(s) similar(es) "
            f"suprimida(s) nos últimos {DLQ_ALERT_DEDUP_WINDOW_SECONDS // 60} min)"
        )
    print(text)

    if SLACK_WEBHOOK_URL:
        try:
            await _send_slack_alert(text)
        except Exception as alert_err:
            print(f"falha ao enviar alerta de DLQ para o Slack: {alert_err}")

    if ALERT_WHATSAPP_ID:
        try:
            await send_whatsapp_message(ALERT_WHATSAPP_ID, text)
        except Exception as alert_err:
            print(f"falha ao enviar alerta de DLQ para o WhatsApp: {alert_err}")


# O WAHA pode entregar o mesmo evento mais de uma vez (webhook configurado na
# sessão E no ambiente global, ou reentrega após falha). Sem esta checagem cada
# cópia seria processada e respondida de novo — a resposta chegava duplicada.
# A chave é o id da mensagem do WhatsApp (estável entre cópias); na falta dele,
# o id do evento. SET NX é atômico, então vale mesmo com vários workers.
EVENT_DEDUP_TTL_SECONDS = 6 * 3600


async def _is_duplicate_event(redis: Redis, body: dict) -> bool:
    raw = body.get("raw_event") or {}
    key_id = (raw.get("payload") or {}).get("id") or raw.get("id")
    if not key_id:
        return False
    won = await redis.set(
        f"seen_event:{key_id}", "1", nx=True, ex=EVENT_DEDUP_TTL_SECONDS
    )
    return not won


async def process_message(
    message: aio_pika.IncomingMessage,
    db_pool: asyncpg.Pool,
    redis: Redis,
):
    async with message.process():
        body = json.loads(message.body)

        if await _is_duplicate_event(redis, body):
            print(
                f"evento duplicado ignorado: {(body.get('raw_event') or {}).get('id')}",
                flush=True,
            )
            return

        last_error: Exception | None = None
        for attempt in range(1, MAX_PROCESSING_ATTEMPTS + 1):
            try:
                await _process_message_body(body, db_pool, redis)
                return
            except Exception as err:  # noqa: BLE001 — captura ampla proposital: qualquer
                # falha aqui deve acionar retry/alerta, não derrubar o worker.
                last_error = err
                if attempt < MAX_PROCESSING_ATTEMPTS:
                    backoff = RETRY_BACKOFF_BASE_SECONDS * (2 ** (attempt - 1))
                    print(
                        f"process_message falhou (tentativa {attempt}/"
                        f"{MAX_PROCESSING_ATTEMPTS}): {err}. "
                        f"Retentando em {backoff}s..."
                    )
                    await asyncio.sleep(backoff)

        # Esgotou as tentativas — alerta e deixa a exceção propagar, o que
        # faz aio_pika rejeitar a mensagem e o dead-letter-exchange
        # encaminhá-la para agent.dlq.
        await record_failure(db_pool, body.get("tenant_id"), last_error)
        await _send_dlq_alert(
            redis, body.get("tenant_id"), body.get("whatsapp_id", "?"), last_error
        )
        raise last_error


async def main():
    ensure_bucket()

    db_pool = await asyncpg.create_pool(DATABASE_URL, min_size=5, max_size=20)
    redis = Redis.from_url(REDIS_URL, decode_responses=True)

    connection = await aio_pika.connect_robust(RABBITMQ_URL)
    channel = await connection.channel()
    await channel.set_qos(prefetch_count=PREFETCH_COUNT)

    exchange = await channel.declare_exchange(
        EXCHANGE_NAME, aio_pika.ExchangeType.TOPIC, durable=True
    )

    dlx = await channel.declare_exchange("agent.dlx", aio_pika.ExchangeType.FANOUT, durable=True)
    dlq = await channel.declare_queue("agent.dlq", durable=True)
    await dlq.bind(dlx)

    queue = await channel.declare_queue(
        QUEUE_NAME,
        durable=True,
        arguments={
            "x-dead-letter-exchange": "agent.dlx",
            "x-message-ttl": 60_000 * 60,  # 1h — evita fila crescer indefinidamente se algo travar
        },
    )
    await queue.bind(exchange, routing_key="tenant.*")
    await queue.bind(exchange, routing_key="onboarding.unknown")

    print("worker started, consuming...")
    await queue.consume(lambda msg: process_message(msg, db_pool, redis))

    await asyncio.Future()  # roda para sempre


if __name__ == "__main__":
    asyncio.run(main())
