"""Detecta o pedido de teste vindo do botão wa.me do site ("Quero testar o PoolFlux por 14 dias [ig]") ou
de uma resposta à mensagem fria ("quero testar"). Conservador: só mensagens curtas que falam em testar; o
resto segue o fluxo normal. O código entre colchetes é a origem do clique (instagram, google, grupo...)."""
from __future__ import annotations

import re

from optout import _normalize, is_opt_out

MAX_WORDS = 14

_PATTERNS = re.compile(
    r"\b("
    r"(quero|queria|gostaria|vou|posso|pode) (de )?(fazer |iniciar |comecar |liberar )?(o |um )?(teste|testar|experimentar)|"
    r"(quero|queria) (o |um )?(teste|testar)|"
    r"testar (o )?(poolflux|app|sistema|gratis)|"
    r"teste (gratis|gratuito|de 14 dias)|"
    r"14 dias"
    r")\b"
)

_ORIGIN = re.compile(r"\[([A-Za-z0-9_.\-]{1,30})\]")


def is_trial_request(body: str | None) -> bool:
    if not body or is_opt_out(body):
        return False
    text = _normalize(_ORIGIN.sub(" ", body))
    if not text or len(text.split()) > MAX_WORDS:
        return False
    return bool(_PATTERNS.search(text))


def trial_origin(body: str | None) -> str | None:
    m = _ORIGIN.search(body or "")
    return m.group(1).lower() if m else None
