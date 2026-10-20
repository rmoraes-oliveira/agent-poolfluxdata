import io
import mimetypes
import os
import uuid

import boto3
import httpx
from openai import AsyncOpenAI

WAHA_BASE_URL = os.environ["WAHA_BASE_URL"]
WAHA_API_KEY = os.environ["WAHA_API_KEY"]

# Transcrição de áudio via Groq (não OpenAI): mesmo modelo Whisper
# (large-v3), custo por minuto bem menor por rodar em hardware
# especializado deles — whisper-large-v3-turbo sai a ~$0.04/hora contra
# ~$0.36/hora do whisper-1 na OpenAI (quase 9x mais barato), com queda
# pequena de acurácia (WER 12% vs ~10%). O agente de chat
# (worker/agent.py) continua na OpenAI — só a transcrição trocou de
# provedor. A Groq expõe uma API compatível com o SDK da OpenAI (mesma
# forma de chamada), então reaproveitamos AsyncOpenAI apontando para o
# base_url deles, em vez de adicionar um SDK novo só para isso.
GROQ_API_KEY = os.environ["GROQ_API_KEY"]
GROQ_WHISPER_MODEL = os.environ.get("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo")

_transcription_client = AsyncOpenAI(
    api_key=GROQ_API_KEY, base_url="https://api.groq.com/openai/v1"
)

S3_ENDPOINT_URL = os.environ["S3_ENDPOINT_URL"]
S3_ACCESS_KEY = os.environ["S3_ACCESS_KEY"]
S3_SECRET_KEY = os.environ["S3_SECRET_KEY"]
S3_BUCKET = os.environ.get("S3_BUCKET", "poolfluxdata-media")
# Região usada na assinatura AWS SigV4 — precisa bater com s3_region no
# garage.toml do servidor (ver esse arquivo). Sem isso (ou com valor
# errado), toda chamada falha com "AuthorizationHeaderMalformed"
# (confirmado em teste manual). Em produção, se trocar para S3/R2 reais,
# ajuste para a região real deles (ex: "us-east-1", "auto").
S3_REGION = os.environ.get("S3_REGION", "garage")

# Host usado para ASSINAR a URL (o que o WAHA de fato vai acessar para
# baixar a foto). Em dev, o worker e o WAHA estão na mesma rede Docker,
# então o próprio S3_ENDPOINT_URL (http://minio:9000) já é alcançável por
# ambos. Em produção, se o storage tiver um endpoint interno distinto do
# domínio público (ex: R2/S3 atrás de CDN), aponte esta variável para o
# domínio público — é isso que vai parar na URL assinada.
S3_PRESIGN_ENDPOINT_URL = os.environ.get("S3_PRESIGN_ENDPOINT_URL") or S3_ENDPOINT_URL

# Validade da URL assinada — tempo suficiente para o WAHA baixar a imagem
# e reenviá-la ao cliente logo após o registro da visita.
PRESIGNED_URL_EXPIRES_SECONDS = 15 * 60

# Limite de tamanho para anexos de visita (foto, documento, vídeo).
# download_and_store_media baixa o arquivo inteiro para memória antes de
# subir ao S3, então isso também é uma proteção contra um vídeo enorme
# esgotar a memória do worker. 20MB cobre folgadamente fotos e a maioria
# dos documentos/vídeos curtos que um técnico mandaria nesse contexto.
MAX_ATTACHMENT_SIZE_BYTES = 20 * 1024 * 1024


class AttachmentTooLargeError(Exception):
    pass

_s3 = boto3.client(
    "s3",
    endpoint_url=S3_ENDPOINT_URL,
    aws_access_key_id=S3_ACCESS_KEY,
    aws_secret_access_key=S3_SECRET_KEY,
    region_name=S3_REGION,
)

# Client separado só para assinar URLs, com o endpoint público — o boto3
# usa o endpoint_url do client tanto para a chamada real (list/put) quanto
# para montar a URL assinada, e esses dois hosts podem ser diferentes.
_s3_presign = boto3.client(
    "s3",
    endpoint_url=S3_PRESIGN_ENDPOINT_URL,
    aws_access_key_id=S3_ACCESS_KEY,
    aws_secret_access_key=S3_SECRET_KEY,
    region_name=S3_REGION,
)


def _rewrite_media_url(media_url: str) -> str:
    """O WAHA monta a URL de mídia do payload do webhook usando o host
    que ELE enxerga como "público" (ex: "http://localhost:3000/..."),
    pensando em quem acessa de fora. O worker roda dentro da rede
    Docker, onde esse host não resolve para o container WAHA — gera
    ConnectError (confirmado em teste real). O path é sempre servido
    pelo mesmo WAHA, então troca-se só o esquema+host pelo
    WAHA_BASE_URL (ex: "http://waha:3000"), mantendo o resto da URL
    intacto."""
    base = httpx.URL(WAHA_BASE_URL)
    return str(httpx.URL(media_url).copy_with(scheme=base.scheme, host=base.host, port=base.port))


def ensure_bucket():
    existing = {b["Name"] for b in _s3.list_buckets().get("Buckets", [])}
    if S3_BUCKET not in existing:
        _s3.create_bucket(Bucket=S3_BUCKET)
    # Bucket fica privado (padrão) — nada de política pública. Acesso às
    # fotos acontece só via URL pré-assinada, gerada sob demanda.


async def download_and_store_media(media_url: str, tenant_id: str) -> str:
    """Baixa uma mídia do WAHA (URL autenticada) e sobe para o storage S3-compatible.

    Usado para qualquer tipo de anexo de visita: foto, documento (ex:
    nota fiscal em PDF) ou vídeo curto (ex: problema no equipamento).

    Retorna a *key* do objeto (não a URL) — a key é o que se grava em
    `visits.photo_urls`, já que uma URL pré-assinada expiraria e ficaria
    inútil para consultas futuras. Gere a URL de acesso com
    `presign(key)` sempre que for de fato exibir/enviar o anexo.

    Levanta AttachmentTooLargeError se o arquivo exceder
    MAX_ATTACHMENT_SIZE_BYTES — baixado em streaming para não precisar
    carregar o excesso em memória antes de rejeitar.
    """
    chunks = []
    total_size = 0

    async with httpx.AsyncClient() as client:
        async with client.stream(
            "GET", _rewrite_media_url(media_url), headers={"X-Api-Key": WAHA_API_KEY}, timeout=30.0
        ) as resp:
            resp.raise_for_status()
            content_type = resp.headers.get("content-type", "application/octet-stream")

            async for chunk in resp.aiter_bytes():
                total_size += len(chunk)
                if total_size > MAX_ATTACHMENT_SIZE_BYTES:
                    raise AttachmentTooLargeError(
                        f"anexo excede o limite de {MAX_ATTACHMENT_SIZE_BYTES} bytes"
                    )
                chunks.append(chunk)

    content = b"".join(chunks)
    ext = mimetypes.guess_extension(content_type) or ""
    key = f"tenants/{tenant_id}/visitas/{uuid.uuid4()}{ext}"

    _s3.put_object(Bucket=S3_BUCKET, Key=key, Body=content, ContentType=content_type)

    return key


def presign(key: str) -> str:
    """Gera uma URL de leitura temporária para uma key já armazenada."""
    return _s3_presign.generate_presigned_url(
        "get_object",
        Params={"Bucket": S3_BUCKET, "Key": key},
        ExpiresIn=PRESIGNED_URL_EXPIRES_SECONDS,
    )


async def download_and_transcribe_audio(media_url: str) -> tuple[str, float]:
    """Baixa um áudio do WAHA (URL autenticada) e transcreve via Whisper
    hospedado na Groq (não OpenAI — ver comentário no topo do módulo).

    O áudio em si não é persistido — só a transcrição em texto importa
    aqui, que passa a ser tratada como se o técnico tivesse digitado a
    mensagem (permite comandos por voz: "registrar visita, pH 7.2...").
    Devolve (texto, duração em segundos).
    """
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            _rewrite_media_url(media_url), headers={"X-Api-Key": WAHA_API_KEY}, timeout=30.0
        )
        resp.raise_for_status()
        content = resp.content
        content_type = resp.headers.get("content-type", "audio/ogg")

    ext = mimetypes.guess_extension(content_type) or ".ogg"
    audio_file = io.BytesIO(content)
    audio_file.name = f"audio{ext}"

    transcription = await _transcription_client.audio.transcriptions.create(
        model=GROQ_WHISPER_MODEL,
        file=audio_file,
        language="pt",
        # verbose_json devolve a duração do áudio, que é o que a Groq cobra (registrada em llm_usage).
        response_format="verbose_json",
    )
    return transcription.text, float(getattr(transcription, "duration", 0) or 0)
