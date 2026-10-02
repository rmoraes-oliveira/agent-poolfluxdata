from datetime import date, datetime
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta

# Same timezone as add_datetime_to_context in worker/agent.py — keeps
# "today" consistent with what the LLM sees, since the container itself
# runs in UTC and could otherwise land on the wrong day near midnight.
_TZ = ZoneInfo("America/Sao_Paulo")


def _to_whatsapp_id(phone: str) -> str:
    digits = "".join(c for c in phone if c.isdigit())
    if not digits.startswith("55"):
        digits = f"55{digits}"
    return f"{digits}@c.us"


def _parse_flexible_date(date_iso: str | None) -> datetime | None:
    """asyncpg requires a real datetime.datetime for a timestamptz
    parameter — passing a string with a ::timestamptz cast in the SQL
    does not work, the driver validates the Python type before it even
    builds the query (confirmed in testing: DataError even with the
    cast in the SQL).

    Accepts both ISO 8601 (the format requested in the tools'
    docstrings) and DD/MM/YYYY — the SYSTEM_PROMPT tells the LLM to
    show dates in Brazilian format in its replies, and it sometimes
    generalizes that to tool arguments too (confirmed in a real test:
    charge_client received due_date="01/10/2026"), so it's more robust
    to accept both than to rely only on the instruction."""
    if date_iso is None:
        return None
    try:
        return datetime.fromisoformat(date_iso)
    except ValueError:
        return datetime.strptime(date_iso, "%d/%m/%Y")


# Vocabulário fixo de chaves do checklist (ver register_visit) —
# qualquer chave fora disso é ignorada por suggest_dosage/
# pool_parameter_trend. _CHECKLIST_KEY_SYNONYMS existe como rede de
# segurança: a docstring de register_visit já instrui o LLM a sempre
# usar as chaves certas, mas isso sozinho já falhou em teste real (o
# LLM gravou "cloro" em algumas visitas e "cloro_livre" em outras,
# silenciosamente quebrando a leitura de tendência/dosagem para
# cloro) — normalizar no código é mais confiável que confiar só na
# instrução.
_CHECKLIST_KEY_SYNONYMS = {
    "cloro": "cloro_livre",
    "chlorine": "cloro_livre",
    "cloro livre": "cloro_livre",
    "ph": "ph",
    "alcalinidade": "alcalinidade",
    "alkalinity": "alcalinidade",
    "limpeza do filtro": "limpeza_filtro",
    "limpeza_filtro": "limpeza_filtro",
    "filter cleaning": "limpeza_filtro",
}


def normalize_checklist(checklist: dict | None) -> dict:
    """Normaliza as chaves de um checklist para o vocabulário fixo
    (ph, cloro_livre, alcalinidade, limpeza_filtro) usando
    _CHECKLIST_KEY_SYNONYMS — chaves que já estão certas passam direto,
    sinônimos conhecidos são corrigidos, e chaves desconhecidas são
    preservadas como estão (não apaga dado, só não participa de
    suggest_dosage/pool_parameter_trend que só olham o vocabulário
    fixo)."""
    if not checklist:
        return {}
    normalized = {}
    for key, value in checklist.items():
        canonical = _CHECKLIST_KEY_SYNONYMS.get(key.strip().lower(), key)
        normalized[canonical] = value
    return normalized


def _next_billing_date(billing_day: int, today: date | None = None) -> date:
    """Returns the next occurrence of billing_day (1-28) from today —
    this month if that day hasn't passed yet, otherwise next month. Used
    by charge_client as the due_date fallback when the technician
    doesn't mention one explicitly, so the client's billing_day (set on
    register_client/update_client) doesn't have to be repeated on every
    charge."""
    today = today or datetime.now(_TZ).date()
    candidate = today.replace(day=billing_day)
    if candidate < today:
        candidate += relativedelta(months=1)
    return candidate
