"""Cliente do WAHA só para a prospecção. Mesmas convenções do worker/waha_client.py (X-Api-Key, sessão
`default`), mas SEM retry no envio: um timeout depois do WAHA já ter aceitado a mensagem duplicaria o
envio, e a regra aqui é nunca mandar duas vezes ao mesmo número."""

import httpx

from .config import Config


def short_id(raw) -> str | None:
    """ID final da mensagem (casa com wa_outbound.msg_id, que guarda só o último trecho)."""
    if isinstance(raw, dict):
        raw = raw.get("_serialized") or raw.get("id")
    if not isinstance(raw, str) or not raw:
        return None
    return raw.rsplit("_", 1)[-1] or None


class Waha:
    def __init__(self, cfg: Config, transport: httpx.AsyncBaseTransport | None = None):
        self.cfg = cfg
        self._client = httpx.AsyncClient(
            base_url=cfg.waha_url, timeout=httpx.Timeout(30.0), headers={"X-Api-Key": cfg.waha_key}, transport=transport
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def check_exists(self, whatsapp_id: str) -> tuple[bool, str]:
        """O número existe no WhatsApp? Devolve (existe, chatId a usar no envio)."""
        phone = whatsapp_id.split("@")[0]
        resp = await self._client.get("/api/contacts/check-exists", params={"phone": phone, "session": self.cfg.session})
        resp.raise_for_status()
        data = resp.json()
        exists = bool(data.get("numberExists"))
        chat_id = data.get("chatId") or whatsapp_id
        return exists, chat_id if exists else whatsapp_id

    async def session_status(self) -> str:
        resp = await self._client.get(f"/api/sessions/{self.cfg.session}")
        resp.raise_for_status()
        return str(resp.json().get("status"))

    async def typing(self, chat_id: str, on: bool) -> None:
        resp = await self._client.post(
            "/api/startTyping" if on else "/api/stopTyping", json={"session": self.cfg.session, "chatId": chat_id}
        )
        resp.raise_for_status()

    async def send_text(self, chat_id: str, text: str) -> str | None:
        resp = await self._client.post("/api/sendText", json={"session": self.cfg.session, "chatId": chat_id, "text": text})
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        # mesma ordem do webhook: _data.key.id primeiro, depois id (texto ou objeto)
        key_id = ((data.get("_data") or {}).get("key") or {}).get("id") or (data.get("key") or {}).get("id")
        return short_id(key_id) or short_id(data.get("id"))
