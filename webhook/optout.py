"""Detecta pedido de saída da lista de prospecção. Conservador de propósito: só marca mensagens curtas e
inequívocas; o resto fica como resposta pendente para decisão manual no admin."""
from __future__ import annotations

import re
import unicodedata

MAX_WORDS = 8

_PATTERNS = re.compile(
    r"\b("
    r"sair|parar|pare|stop|cancelar|descadastr\w*|"
    r"(me )?(tira|tire|retira|retire|remove|remova|exclui|exclua) (meu|o meu|esse|este)? ?(numero|contato|nome)?( da lista)?|"
    r"(me )?(tira|tire|remove|remova|exclui|exclua) (da|dessa|desta) lista|"
    r"nao (quero|tenho interesse|me (mande|envie|chame)|mande|envie)( mais)?|"
    r"(pare|para|parar) de (me )?(mandar|enviar|chamar)|"
    r"sem interesse|nao me interessa|nao tenho interesse"
    r")\b"
)

# Frases que parecem pedido de saída mas não são (ex.: "vou sair agora", "ainda não sei").
_NEGATIVE = re.compile(r"\b(vou sair|ja sai|sair de casa|sair do trabalho|sair hoje|sair agora)\b")


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def is_opt_out(body: str | None) -> bool:
    if not body:
        return False
    text = _normalize(body)
    if not text or len(text.split()) > MAX_WORDS:
        return False
    if _NEGATIVE.search(text):
        return False
    return bool(_PATTERNS.search(text))
