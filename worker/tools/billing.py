import json
import os

import asyncpg
import httpx
from agno.run.base import RunContext

from billing import (
    APP_URL,
    HISTORY_WARNING_FACTOR,
    create_charge_and_generate_link,
    expire_payment_link,
    normalize_payment_method,
    validate_charge_amount,
)
from client_messaging import guarded_client_send, notifications_enabled, payment_link_message
from confirmation import require_confirmation

from ._shared import (
    _next_billing_date,
    _parse_flexible_date,
    _to_whatsapp_id,
    resolve_pool_id,
)

ONBOARDING_INTERNAL_URL = os.environ.get("ONBOARDING_INTERNAL_URL", "http://onboarding:3001")


async def manage_subscription(run_context: RunContext) -> dict:
    """Link for the technician to manage their own PoolFluxData subscription (change card, invoices, cancel)."""
    tenant_id: str = run_context.dependencies["tenant_id"]

    async with httpx.AsyncClient(base_url=ONBOARDING_INTERNAL_URL) as client:
        resp = await client.post(
            "/api/stripe/portal", json={"tenantId": tenant_id}, timeout=15.0
        )

    if resp.status_code != 200:
        return {"error": resp.json().get("error", "não foi possível gerar o link agora")}

    return {"link": resp.json()["url"]}


async def connect_payments(run_context: RunContext) -> dict:
    """Link to set up receiving payments from final clients (Stripe Connect). Use when they ask how to receive payment, or before charge_client if receiving isn't set up. Stripe approval arrives later via WhatsApp."""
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
    """Generates a charge for a final client (real money; payment link on the technician's Connect account). connect_payments first if receiving isn't set up. client_name = name as mentioned NOW, validated against client_id. due_date optional (defaults to the client's billing_day). On success, offer send_payment_link_to_client."""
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

    amount, amount_error = validate_charge_amount(amount)
    if amount_error:
        return {"error": amount_error}

    due_date_parsed = _parse_flexible_date(due_date)
    due_date_final = due_date_parsed.date() if due_date_parsed else None
    if due_date_final is None and client_row["billing_day"] is not None:
        due_date_final = _next_billing_date(client_row["billing_day"])

    summary = f"Gerar uma cobrança de R$ {amount:.2f} para {client_row['name']}"
    if due_date_final:
        summary += f", vencimento {due_date_final.strftime('%d/%m/%Y')}"
    summary += "."
    highest_before = await conn.fetchval(
        "select max(amount) from charges where client_id = $1 and status <> 'cancelled'",
        client_id,
    )
    if highest_before and amount > float(highest_before) * HISTORY_WARNING_FACTOR:
        summary += (
            f" ⚠️ Atenção: é bem mais que a maior cobrança anterior desse "
            f"cliente (R$ {float(highest_before):.2f})."
        )
    pending = await require_confirmation(
        run_context,
        "charge_client",
        {"client_id": client_id, "amount": amount, "due_date": due_date, "pool_id": pool_id},
        summary,
    )
    if pending:
        return pending

    return await create_charge_and_generate_link(
        conn, tenant_id, client_id, client_row["name"], amount,
        due_date_final,
        pool_id,
    )


async def mark_charge_paid(
    client_name: str,
    payment_method: str,
    run_context: RunContext,
    charge_id: str | None = None,
) -> dict:
    """Marks a charge PAID when the final client paid outside the payment link (pix, dinheiro, transferencia, cartao, outro). client_name as mentioned NOW; payment_method: ask if not said. If the client has several open charges the result lists them: ask which, then call again with charge_id. Also disables the payment link."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]

    method = normalize_payment_method(payment_method)
    if method is None:
        return {
            "error": (
                f"forma de pagamento '{payment_method}' não reconhecida — pergunte ao "
                "técnico: pix, dinheiro, transferência, cartão ou outro"
            )
        }

    rows = await conn.fetch(
        """select c.id, c.amount, c.due_date, c.status, cl.name as client
           from charges c join clients cl on cl.id = c.client_id
           where c.status in ('pending', 'overdue')
             and ($1::uuid is null or c.id = $1)
             and ($1::uuid is not null or cl.name ilike $2)
           order by c.due_date nulls last
           limit 10""",
        charge_id, f"%{client_name}%",
    )
    if not rows:
        return {"error": f"não há cobrança em aberto para '{client_name}'"}
    if len(rows) > 1:
        return {
            "error": "mais de uma cobrança em aberto — pergunte ao técnico qual foi paga e chame de novo com charge_id",
            "charges": [
                {
                    "charge_id": str(r["id"]),
                    "client": r["client"],
                    "amount": float(r["amount"]),
                    "due_date": r["due_date"].isoformat() if r["due_date"] else None,
                    "status": r["status"],
                }
                for r in rows
            ],
        }

    charge = rows[0]
    summary = (
        f"Marcar como paga a cobrança de R$ {float(charge['amount']):.2f} de "
        f"{charge['client']}"
    )
    if charge["due_date"]:
        summary += f" (vencimento {charge['due_date'].strftime('%d/%m/%Y')})"
    summary += f", recebida em {method}. O link de pagamento será desativado."

    # Fingerprint pela cobrança resolvida (não pelo nome digitado): a segunda
    # chamada, depois do "sim", tem que cair na mesma confirmação.
    pending = await require_confirmation(
        run_context,
        "mark_charge_paid",
        {"charge_id": str(charge["id"]), "payment_method": method},
        summary,
    )
    if pending:
        return pending

    # Idempotente: só baixa se ainda estiver em aberto (o webhook do Stripe pode
    # ter baixado no meio tempo).
    updated = await conn.fetchrow(
        """update charges set status = 'paid', paid_at = now(), payment_method = $2
           where id = $1 and status in ('pending', 'overdue')
           returning stripe_checkout_session_id""",
        charge["id"], method,
    )
    if updated is None:
        return {"error": "essa cobrança já foi baixada (talvez o cliente tenha pago pelo link agora)"}

    link_disabled = await expire_payment_link(updated["stripe_checkout_session_id"])
    return {
        "paid": True,
        "client_name": charge["client"],
        "amount": float(charge["amount"]),
        "payment_method": method,
        "payment_link_disabled": link_disabled,
    }


async def send_payment_link_to_client(charge_id: str, run_context: RunContext) -> dict:
    """Sends the payment link of an already generated charge to the client's WhatsApp, only after charge_client succeeded and the technician confirmed. Errors if the client has no phone on file."""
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
    message = payment_link_message(row["name"].split()[0], float(row["amount"]), short_link)
    tenant_id: str = run_context.dependencies["tenant_id"]
    redis = run_context.dependencies.get("redis")

    # Sem as notificações ligadas, o assistente NÃO escreve para o cliente final: devolve o texto
    # pronto para o técnico encaminhar do próprio WhatsApp. Sem confirmação, pois nada sai.
    if not await notifications_enabled(conn, tenant_id):
        return {
            "sent": False, "notifications_off": True, "client_name": row["name"],
            "message_to_forward": message,
        }

    pending = await require_confirmation(
        run_context,
        "send_payment_link_to_client",
        {"charge_id": charge_id},
        f"Enviar o link de pagamento de R$ {float(row['amount']):.2f} "
        f"para o WhatsApp de {row['name']}.",
    )
    if pending:
        return pending

    async def _send():
        await send_whatsapp_message(client_whatsapp_id, message)

    status = await guarded_client_send(redis, conn, tenant_id, _send)
    if status != "sent":
        # Teto do dia ou fila de envio cheia: o técnico encaminha o texto ele mesmo.
        return {
            "sent": False, "reason": status, "client_name": row["name"],
            "message_to_forward": message,
        }
    return {"sent": True, "client_name": row["name"]}


async def check_pending_charges(
    run_context: RunContext, client_name: str | None = None
) -> list[dict]:
    """Lists pending AND overdue charges, optionally by client. Overdue is more urgent: say so."""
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
    """Product consumption and revenue received in the last N days (default 30), optionally by client. For period summaries, product spent or revenue."""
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
    run_context: RunContext,
    client_name: str | None = None,
    pool_id: str | None = None,
    visit_count: int = 5,
) -> dict:
    """How a pool's pH, chlorine and alkalinity CHANGED across its last N completed visits (default 5). Only for evolution over time (rising/falling); for the current state use suggest_dosage."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    pool_id, resolve_error = await resolve_pool_id(conn, pool_id, client_name)
    if resolve_error:
        return resolve_error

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
    run_context: RunContext,
    client_name: str | None = None,
    pool_id: str | None = None,
) -> dict:
    """Suggests a product adjustment from the LATEST reading and the average of recent consumption. Use for dosage tips and for "are the pool's parameters ok/good?" (current state)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    pool_id, resolve_error = await resolve_pool_id(conn, pool_id, client_name)
    if resolve_error:
        return resolve_error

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
