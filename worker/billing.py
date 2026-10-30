import os

import asyncpg
import httpx

ONBOARDING_INTERNAL_URL = os.environ.get("ONBOARDING_INTERNAL_URL", "http://onboarding:3001")
# Public-facing URL (not the internal Docker one) — used to build the
# short payment link sent over WhatsApp (/c/{charge_id} redirects to the
# real Stripe Checkout URL, which is 200+ chars and renders badly in
# some WhatsApp clients).
APP_URL = os.environ.get("APP_URL", "http://localhost:3001")

# Sanity bounds for charges requested through the agent (the LLM can
# misread "150" as 150000 or pass a negative number). The scheduler
# doesn't use these — its amounts come from pools.monthly_fee.
MIN_CHARGE_AMOUNT = float(os.environ.get("MIN_CHARGE_AMOUNT", "1"))
MAX_CHARGE_AMOUNT = float(os.environ.get("MAX_CHARGE_AMOUNT", "10000"))
# A charge this many times above the client's highest previous one gets
# a warning in the confirmation message.
HISTORY_WARNING_FACTOR = 3


# Formas de pagamento aceitas na baixa manual (mark_charge_paid). "stripe" é
# reservado ao webhook, não pode ser informado pelo agente.
PAYMENT_METHODS = {
    "pix": "pix",
    "dinheiro": "dinheiro", "especie": "dinheiro", "cash": "dinheiro", "em maos": "dinheiro",
    "transferencia": "transferencia", "ted": "transferencia", "doc": "transferencia",
    "deposito": "transferencia", "boleto": "transferencia",
    "cartao": "cartao", "debito": "cartao", "credito": "cartao", "maquininha": "cartao",
    "outro": "outro", "outra": "outro",
}


def normalize_payment_method(raw) -> str | None:
    """Forma de pagamento canônica (pix, dinheiro, transferencia, cartao, outro)
    ou None se não reconhecida."""
    import unicodedata
    text = unicodedata.normalize("NFKD", str(raw or "").casefold())
    text = "".join(c for c in text if not unicodedata.combining(c)).strip()
    return PAYMENT_METHODS.get(text)


async def expire_payment_link(session_id: str | None) -> bool:
    """Expira a Checkout Session do Stripe (via onboarding, rede interna) para o
    cliente não pagar de novo uma cobrança já baixada. Melhor esforço: falha de
    rede ou sessão já paga/expirada devolve False, sem derrubar a baixa."""
    if not session_id:
        return False
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{ONBOARDING_INTERNAL_URL}/api/cobranca/expirar",
                json={"sessionId": session_id},
            )
        return resp.status_code == 200 and bool(resp.json().get("expired"))
    except (httpx.HTTPError, ValueError):
        return False


def validate_charge_amount(amount) -> tuple[float | None, str | None]:
    """Returns (amount rounded to cents, None) or (None, error message)."""
    try:
        value = round(float(amount), 2)
    except (TypeError, ValueError):
        return None, "valor da cobrança inválido"
    if value != value or value in (float("inf"), float("-inf")):
        return None, "valor da cobrança inválido"
    if value < MIN_CHARGE_AMOUNT or value > MAX_CHARGE_AMOUNT:
        return None, (
            f"valor R$ {value:.2f} fora do permitido (entre R$ {MIN_CHARGE_AMOUNT:.2f} "
            f"e R$ {MAX_CHARGE_AMOUNT:.2f}) — peça ao técnico para confirmar o valor"
        )
    return value, None


async def create_charge_and_generate_link(
    conn: asyncpg.Connection,
    tenant_id: str,
    client_id: str,
    client_name: str,
    amount: float,
    due_date=None,
    pool_id: str | None = None,
) -> dict:
    """Creates the row in `charges` and calls the onboarding API to
    generate the payment link (Stripe Checkout on the technician's
    Connect account). Logic shared between the `charge_client` tool
    (`worker/tools/billing.py`, called by the agent on the technician's
    request) and the recurring monthly charge scheduler
    (`worker/scheduler.py`), to avoid duplicating the HTTP call and
    error handling in two places.

    Lives in a module separate from agent.py on purpose: agent.py builds
    an Agno Agent/RedisDb at module level, which would trigger that
    whole setup (and require REDIS_URL/OPENAI_API_KEY) just for the
    scheduler to reuse this function — the scheduler doesn't talk to
    the LLM.

    Assumes `conn` already has `app.tenant_id` set (RLS) — the caller is
    responsible for that.

    client_name is passed explicitly (not re-fetched by the onboarding
    endpoint) on purpose: the HTTP call happens inside the same
    transaction that INSERTed this charge (worker/main.py wraps the
    whole message processing in a transaction, because of RLS) — the
    onboarding service uses a separate connection pool, so before the
    commit it wouldn't see the freshly created charge (standard Postgres
    transaction isolation). Confirmed in a real test: re-querying there
    returned "cobrança não encontrada" even with the row already
    inserted.

    For the same reason, the onboarding endpoint does NOT write
    stripe_checkout_session_id/payment_link back onto this row itself
    — an UPDATE from its separate connection pool would block on the
    row lock held by this transaction and never complete in time
    (confirmed in a real test: the link came back correctly in the HTTP
    response, but was never persisted in the database). This function
    persists those fields itself, right here, using the same `conn`
    that already holds the lock.
    """
    row = await conn.fetchrow(
        """insert into charges (tenant_id, client_id, pool_id, amount, due_date)
           values ($1::uuid, $2, $3, $4, $5)
           returning id""",
        tenant_id, client_id, pool_id, amount, due_date,
    )
    charge_id = row["id"]

    async with httpx.AsyncClient(base_url=ONBOARDING_INTERNAL_URL) as client:
        resp = await client.post(
            "/api/cobranca",
            json={
                "tenantId": tenant_id,
                "cobrancaId": str(charge_id),
                "valor": amount,
                "clienteNome": client_name,
            },
            timeout=15.0,
        )

    if resp.status_code != 200:
        # A resposta pode não ser JSON (ex: 500 em HTML do Next); nunca deixar
        # isso estourar e esconder o motivo do técnico.
        try:
            detail = resp.json().get("error")
        except ValueError:
            detail = None
        return {
            "charge_id": str(charge_id),
            "error": detail or "não foi possível gerar o link de pagamento agora, tente de novo em alguns minutos",
        }

    body = resp.json()
    await conn.execute(
        "update charges set stripe_checkout_session_id = $2, payment_link = $3 where id = $1",
        charge_id, body["sessionId"], body["url"],
    )

    # Return the short link (not the raw Stripe URL) — this is what
    # gets sent to the technician/client over WhatsApp. The real Stripe
    # URL is still stored in payment_link for /c/{charge_id} to
    # redirect to.
    return {"charge_id": str(charge_id), "payment_link": f"{APP_URL}/c/{charge_id}"}
