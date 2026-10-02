import json
import os

import asyncpg
import httpx
from agno.run.base import RunContext

from billing import APP_URL, create_charge_and_generate_link

from ._shared import _next_billing_date, _parse_flexible_date, _to_whatsapp_id

ONBOARDING_INTERNAL_URL = os.environ.get("ONBOARDING_INTERNAL_URL", "http://onboarding:3001")


async def manage_subscription(run_context: RunContext) -> dict:
    """Generates a link for the technician to manage their own
    PoolFluxData subscription (change card, view invoices, cancel). Use
    when the technician asks to see/change/cancel the subscription,
    change payment method, or ask for the invoice/receipt."""
    tenant_id: str = run_context.dependencies["tenant_id"]

    async with httpx.AsyncClient(base_url=ONBOARDING_INTERNAL_URL) as client:
        resp = await client.post(
            "/api/stripe/portal", json={"tenantId": tenant_id}, timeout=15.0
        )

    if resp.status_code != 200:
        return {"error": resp.json().get("error", "não foi possível gerar o link agora")}

    return {"link": resp.json()["url"]}


async def connect_payments(run_context: RunContext) -> dict:
    """Generates a link for the technician to set up receiving payments
    from their final clients (Stripe Connect — bank details, documents).
    Use when the technician asks how to receive payment from clients, or
    before the first time they try to use charge_client without having
    set this up yet. After filling in the details on the link, the
    technician receives a confirmation via WhatsApp as soon as Stripe
    approves it (may take a few minutes)."""
    tenant_id: str = run_context.dependencies["tenant_id"]

    # 30s (not 15s) because this endpoint calls the real Stripe API to
    # create/update the Connect account — an external network call, not
    # just the local onboarding service. Confirmed in testing: 15s
    # already caused a ReadTimeout on a call that took ~0.5s most of the
    # time, but it's better to have slack than to fail from an
    # occasional Stripe slowdown.
    async with httpx.AsyncClient(base_url=ONBOARDING_INTERNAL_URL) as client:
        resp = await client.post(
            "/api/stripe/connect/onboard", json={"tenantId": tenant_id}, timeout=30.0
        )

    if resp.status_code != 200:
        return {"error": resp.json().get("error", "não foi possível gerar o link agora")}

    return {"link": resp.json()["url"]}


async def charge_client(
    client_id: str,
    client_name: str,
    amount: float,
    run_context: RunContext,
    due_date: str | None = None,
    pool_id: str | None = None,
) -> dict:
    """Generates a charge for a final client (real money — payment link
    on the technician's Connect account, platform commission auto
    retained). Use connect_payments first if receiving isn't set up yet.
    client_name must be the name as mentioned NOW (not copied from
    history) — validated against client_id before charging. due_date
    optional: falls back to the client's billing_day automatically. On
    success, offer send_payment_link_to_client (with its own
    confirmation)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    tenant_id: str = run_context.dependencies["tenant_id"]

    # Safety lock: charge_client involves real money, so client_id can't
    # just be "trusted" — the LLM has already reused a stale id from the
    # conversation history in a real test (see commit that added this
    # comment). Confirm the name matches the active record before
    # proceeding; avoids generating a charge for the wrong person because
    # of a stale ID.
    client_row = await conn.fetchrow(
        "select name, billing_day from clients where id = $1 and active", client_id
    )
    if client_row is None:
        return {"error": "cliente não encontrado (ou está inativo) — chame search_client de novo para confirmar o client_id"}
    if client_name.strip().lower() not in client_row["name"].lower():
        return {
            "error": (
                f"client_id não corresponde a '{client_name}' (o cadastro é de "
                f"'{client_row['name']}') — chame search_client de novo para achar o client_id certo"
            )
        }

    due_date_parsed = _parse_flexible_date(due_date)
    due_date_final = due_date_parsed.date() if due_date_parsed else None
    if due_date_final is None and client_row["billing_day"] is not None:
        due_date_final = _next_billing_date(client_row["billing_day"])

    return await create_charge_and_generate_link(
        conn, tenant_id, client_id, client_row["name"], amount,
        due_date_final,
        pool_id,
    )


async def send_payment_link_to_client(charge_id: str, run_context: RunContext) -> dict:
    """Sends the payment link of an already generated charge straight to
    the final client's own WhatsApp (not the technician's). Use this
    only after charge_client succeeded and the technician confirmed they
    want the client notified directly — never send without that
    confirmation. Requires the client to have a phone number on file;
    returns an error if they don't (technician must pass the link along
    manually in that case)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    (send_whatsapp_message,) = run_context.dependencies["send_whatsapp_message"]

    row = await conn.fetchrow(
        """select c.payment_link, c.amount, cl.name, cl.phone
           from charges c join clients cl on cl.id = c.client_id
           where c.id = $1""",
        charge_id,
    )
    if row is None:
        return {"error": "cobrança não encontrada — chame charge_client de novo se necessário"}
    if not row["payment_link"]:
        return {"error": "essa cobrança ainda não tem link de pagamento gerado"}
    if not row["phone"]:
        return {"error": f"{row['name']} não tem telefone cadastrado — repasse o link manualmente"}

    client_whatsapp_id = _to_whatsapp_id(row["phone"])
    # Short link (/c/{charge_id}), not the raw payment_link — the real
    # Stripe Checkout URL is 200+ chars and renders badly/gets truncated
    # in some WhatsApp clients.
    short_link = f"{APP_URL}/c/{charge_id}"
    message = (
        f"Olá, {row['name'].split()[0]}! 🏊\n"
        f"Você tem uma cobrança de manutenção de piscina no valor de "
        f"R$ {row['amount']:.2f}.\n"
        f"Pague com segurança pelo link: {short_link}"
    )
    await send_whatsapp_message(client_whatsapp_id, message)
    return {"sent": True, "client_name": row["name"]}


async def check_pending_charges(
    run_context: RunContext, client_name: str | None = None
) -> list[dict]:
    """Lists pending AND overdue charges (anything not yet paid),
    optionally filtered by client. overdue means the due_date already
    passed without payment — mention that distinction to the technician
    when present, it's more urgent than a regular pending charge."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    if client_name:
        rows = await conn.fetch(
            """select c.id, c.amount, c.due_date, c.status, cl.name as client
               from charges c join clients cl on cl.id = c.client_id
               where c.status in ('pending', 'overdue') and cl.name ilike $1
               order by c.due_date""",
            f"%{client_name}%",
        )
    else:
        rows = await conn.fetch(
            """select c.id, c.amount, c.due_date, c.status, cl.name as client
               from charges c join clients cl on cl.id = c.client_id
               where c.status in ('pending', 'overdue')
               order by c.due_date
               limit 20"""
        )
    return [dict(r) for r in rows]


async def products_usage_report(
    run_context: RunContext,
    days: int = 30,
    client_name: str | None = None,
) -> dict:
    """Report on chemical product consumption and revenue received in
    the last N days (default 30), optionally filtered by client. Use
    when the technician asks for a period summary/report, how much
    product was spent, or how much revenue was made."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]

    consumption_rows = await conn.fetch(
        """select p.name as nome, p.unit as unidade, sum(vp.quantity) as total
           from visit_products vp
           join products p on p.id = vp.product_id
           join visits v on v.id = vp.visit_id
           join pools pi on pi.id = v.pool_id
           join clients cl on cl.id = pi.client_id
           where v.status = 'completed'
             and v.visit_date >= now() - make_interval(days => $1)
             and ($2::text is null or cl.name ilike $2)
           group by p.name, p.unit
           order by p.name""",
        days, f"%{client_name}%" if client_name else None,
    )

    revenue_row = await conn.fetchrow(
        """select coalesce(sum(c.amount), 0) as total_pago, count(*) as qtd_pagas
           from charges c
           join clients cl on cl.id = c.client_id
           where c.status = 'paid'
             and c.paid_at >= now() - make_interval(days => $1)
             and ($2::text is null or cl.name ilike $2)""",
        days, f"%{client_name}%" if client_name else None,
    )

    visits_row = await conn.fetchrow(
        """select count(*) as qtd
           from visits v
           join pools pi on pi.id = v.pool_id
           join clients cl on cl.id = pi.client_id
           where v.status = 'completed'
             and v.visit_date >= now() - make_interval(days => $1)
             and ($2::text is null or cl.name ilike $2)""",
        days, f"%{client_name}%" if client_name else None,
    )

    return {
        "period_days": days,
        "visits_completed": visits_row["qtd"],
        "products_consumption": [dict(r) for r in consumption_rows],
        "revenue_received": float(revenue_row["total_pago"]),
        "charges_paid": revenue_row["qtd_pagas"],
    }


# Reference ideal ranges for the most common checklist parameters — used
# by suggest_dosage to decide whether a pool's last reading is outside
# the ideal. This is not a table of exact dosage rules (that varies by
# volume/product/brand): it only serves as an objective starting point
# for the LLM before giving the suggestion in natural language, and may
# diverge from what the technician uses in practice.
_IDEAL_RANGES = {
    "ph": (7.2, 7.6),
    "cloro_livre": (1.0, 3.0),
    "alcalinidade": (80, 120),
}


async def pool_parameter_trend(
    pool_id: str,
    run_context: RunContext,
    visit_count: int = 5,
) -> dict:
    """Shows how a pool's checklist parameters (pH, chlorine, alkalinity)
    changed across its last N completed visits (default 5) — use when
    the technician asks if a parameter has been trending up/down/stable
    over time, not just the latest reading (suggest_dosage only looks at
    the most recent visit). Useful for spotting a recurring problem
    (e.g. pH consistently dropping suggests a leak or wrong product
    dosage, not a one-off reading)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]

    rows = await conn.fetch(
        """select checklist, visit_date
           from visits
           where pool_id = $1 and status = 'completed' and checklist is not null
           order by visit_date desc
           limit $2""",
        pool_id, visit_count,
    )
    if not rows:
        return {"error": "nenhuma visita concluída com checklist registrado para essa piscina ainda"}

    # Mais antiga primeiro, pra tendência fazer sentido cronológico.
    visits = list(reversed(rows))

    readings = {}
    for row in visits:
        checklist = json.loads(row["checklist"]) if isinstance(row["checklist"], str) else row["checklist"]
        for parameter in _IDEAL_RANGES:
            value = checklist.get(parameter)
            if value is None:
                continue
            readings.setdefault(parameter, []).append(
                {"visit_date": row["visit_date"].isoformat(), "value": float(value)}
            )

    trends = {}
    for parameter, history in readings.items():
        if len(history) < 2:
            trend = "insuficiente (só 1 leitura)"
        else:
            delta = history[-1]["value"] - history[0]["value"]
            if abs(delta) < 0.05 * (history[0]["value"] or 1):
                trend = "estável"
            else:
                trend = "subindo" if delta > 0 else "descendo"
        trends[parameter] = {"trend": trend, "history": history}

    return {"visits_analyzed": len(visits), "parameter_trends": trends}


async def suggest_dosage(
    pool_id: str,
    run_context: RunContext,
) -> dict:
    """Suggests a product adjustment for a pool, based on the last
    recorded reading and the average of recent visits (consumption
    history). Use when the technician asks for a dosage
    suggestion/tip, or asks if the pool's parameters are good."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]

    last_visit = await conn.fetchrow(
        """select checklist, visit_date
           from visits
           where pool_id = $1 and status = 'completed' and checklist is not null
           order by visit_date desc
           limit 1""",
        pool_id,
    )
    if last_visit is None:
        return {"error": "nenhuma visita concluída com checklist registrado para essa piscina ainda"}

    checklist = json.loads(last_visit["checklist"]) if isinstance(last_visit["checklist"], str) else last_visit["checklist"]

    out_of_range = {}
    for parameter, (minimum, maximum) in _IDEAL_RANGES.items():
        value = checklist.get(parameter)
        if value is None:
            continue
        if not (minimum <= float(value) <= maximum):
            out_of_range[parameter] = {"current_value": value, "ideal_range": [minimum, maximum]}

    average_products_rows = await conn.fetch(
        """select p.name as nome, p.unit as unidade, avg(vp.quantity) as media_por_visita
           from visit_products vp
           join products p on p.id = vp.product_id
           join visits v on v.id = vp.visit_id
           where v.pool_id = $1 and v.status = 'completed'
           group by p.name, p.unit
           order by p.name
           limit 10""",
        pool_id,
    )

    return {
        "last_reading": checklist,
        "last_visit_date": last_visit["visit_date"].isoformat(),
        "parameters_out_of_range": out_of_range,
        "average_products_per_visit": [dict(r) for r in average_products_rows],
    }
