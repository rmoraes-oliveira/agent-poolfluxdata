import asyncio
import os

import httpx

WAHA_BASE_URL = os.environ["WAHA_BASE_URL"]
WAHA_API_KEY = os.environ["WAHA_API_KEY"]

# O engine padrão do WAHA (WEBJS) roda sobre Chromium/Puppeteer — a
# latência de envio varia bem mais que uma API REST comum, principalmente
# logo após a sessão (re)iniciar (Chromium ainda "aquecendo"). O default
# do httpx (5s) já causou um ReadTimeout real nesse cenário; 30s dá
# folga, e um retry cobre timeouts pontuais sem mascarar falha persistente.
_TIMEOUT = httpx.Timeout(30.0)
_MAX_ATTEMPTS = 2


async def _post_with_retry(path: str, json: dict):
    async with httpx.AsyncClient(base_url=WAHA_BASE_URL, timeout=_TIMEOUT) as client:
        last_error: Exception | None = None
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                resp = await client.post(path, json=json, headers={"X-Api-Key": WAHA_API_KEY})
                resp.raise_for_status()
                return
            except (httpx.TimeoutException, httpx.ConnectError) as err:
                last_error = err
                if attempt < _MAX_ATTEMPTS:
                    await asyncio.sleep(1)
        raise last_error


async def send_whatsapp_message(whatsapp_id: str, text: str):
    await _post_with_retry(
        "/api/sendText", {"session": "default", "chatId": whatsapp_id, "text": text}
    )


async def send_whatsapp_image(whatsapp_id: str, image_url: str, caption: str = ""):
    await _post_with_retry(
        "/api/sendImage",
        {
            "session": "default",
            "chatId": whatsapp_id,
            "file": {"url": image_url},
            "caption": caption,
        },
    )


async def send_whatsapp_file(whatsapp_id: str, file_url: str, filename: str, caption: str = ""):
    """Envia qualquer tipo de arquivo (documento, vídeo etc) — diferente
    de send_whatsapp_image, que só faz sentido para imagens (preview
    inline). O WAHA aceita esse endpoint para qualquer mimetype."""
    await _post_with_retry(
        "/api/sendFile",
        {
            "session": "default",
            "chatId": whatsapp_id,
            "file": {"url": file_url, "filename": filename},
            "caption": caption,
        },
    )
