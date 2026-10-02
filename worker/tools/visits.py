import json
import mimetypes

import asyncpg
from agno.run.base import RunContext
from redis.asyncio import Redis

from media import presign

from ._shared import (
    _parse_flexible_date,
    _to_whatsapp_id,
    normalize_checklist,
    resolve_pool_id,
)


def _format_checklist(checklist: dict) -> str:
    labels = {
        "ph": "pH",
        "cloro_livre": "Cloro livre",
        "alcalinidade": "Alcalinidade",
        "limpeza_filtro": "Limpeza do filtro",
    }
    lines = []
    for key, value in checklist.items():
        label = labels.get(key, key.replace("_", " ").capitalize())
        if isinstance(value, bool):
            lines.append(f"✅ {label}" if value else f"❌ {label}")
        else:
            lines.append(f"✅ {label}: {value}")
    return "\n".join(lines)


def _build_client_summary(
    client_name: str,
    visit_date,
    checklist: dict,
    notes: str | None,
    products: list[dict],
) -> str:
    parts = [
        f"Olá, {client_name.split()[0]}! 🏊",
        f"Visita técnica realizada em {visit_date.strftime('%d/%m/%Y às %H:%M')}",
        "",
    ]
    if checklist:
        parts.append(_format_checklist(checklist))
        parts.append("")
    if products:
        parts.append("Produtos aplicados:")
        for p in products:
            parts.append(f"- {p['nome']}: {p['quantidade']} {p['unidade']}")
        parts.append("")
    if notes:
        parts.append(f"Observações: {notes}")
        parts.append("")
    parts.append("Qualquer dúvida, fale com seu técnico! 🙂")
    return "\n".join(parts).strip()


async def register_visit(
    run_context: RunContext,
    client_name: str | None = None,
    pool_id: str | None = None,
    checklist: dict | None = None,
    notes: str | None = None,
    scheduled_visit_id: str | None = None,
    visit_date_override: str | None = None,
    products_used: list[dict] | None = None,
) -> dict:
    """Registers a maintenance visit. Pass client_name (as mentioned NOW) —
    the pool is resolved automatically; if several match you get candidates
    back, then repeat with pool_id. No lookup needed first. Default date:
    now; use visit_date_override (ISO 8601) only for an explicitly mentioned
    past day. scheduled_visit_id completes an existing schedule entry
    (only if the technician says it was scheduled; omit otherwise, never
    look it up first). products_used:
    [{"nome":..., "quantidade":..., "unidade":...}].

    checklist keys MUST be exactly "ph", "cloro_livre", "alcalinidade"
    (numbers) and "limpeza_filtro" (boolean) — never synonyms like "cloro";
    other keys are ignored by suggest_dosage/pool_parameter_trend.

    Pending photos/docs attach automatically; the client gets a WhatsApp
    summary if they have a phone on file."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    pool_id, resolve_error = await resolve_pool_id(conn, pool_id, client_name)
    if resolve_error:
        return resolve_error
    redis: Redis = run_context.dependencies["redis"]
    pending_media_key: str = run_context.dependencies["pending_media_key"]
    (send_whatsapp_message,) = run_context.dependencies["send_whatsapp_message"]
    (send_whatsapp_image,) = run_context.dependencies["send_whatsapp_image"]
    (send_whatsapp_file,) = run_context.dependencies["send_whatsapp_file"]

    # Attachments (photo/document/video) the technician already sent in
    # the conversation before this command (see
    # worker/main.py::_handle_incoming_media). Each entry in the buffer
    # is a JSON {"key": ..., "mimetype": ...} — the key is what persists
    # in visits.photo_urls (permanent; a pre-signed URL would expire and
    # become useless for future queries); the mimetype only matters here,
    # to decide how to resend it to the client. Consumed here and removed
    # from the buffer so it doesn't leak into the next visit.
    raw_entries = await redis.lrange(pending_media_key, 0, -1)
    if raw_entries:
        await redis.delete(pending_media_key)
    attachments = [json.loads(entry) for entry in raw_entries]
    attachment_keys = [a["key"] for a in attachments]
    visit_date_parsed = _parse_flexible_date(visit_date_override)
    normalized_checklist = normalize_checklist(checklist)

    if scheduled_visit_id:
        # Completes the visit that already existed as a schedule entry,
        # instead of creating a new row — preserves the link to the
        # recurrence series (recurrence_origin_id).
        row = await conn.fetchrow(
            """update visits
               set status = 'completed', visit_date = coalesce($6::timestamptz, now()),
                   checklist = $2, notes = $3, photo_urls = $4
               where id = $1 and pool_id = $5
               returning id, visit_date""",
            scheduled_visit_id, json.dumps(normalized_checklist), notes,
            attachment_keys or None, pool_id, visit_date_parsed,
        )
        if row is None:
            return {"error": "scheduled_visit_id não encontrada para essa piscina"}
    else:
        row = await conn.fetchrow(
            """insert into visits
                   (tenant_id, pool_id, status, visit_date, checklist, notes, photo_urls)
               values (current_setting('app.tenant_id')::uuid, $1, 'completed', coalesce($5::timestamptz, now()), $2, $3, $4)
               returning id, visit_date""",
            pool_id, json.dumps(normalized_checklist), notes, attachment_keys or None,
            visit_date_parsed,
        )
    visit_id = row["id"]
    visit_date = row["visit_date"]

    # Reconciles this visit with visit_products: removes the products
    # recorded before (relevant if scheduled_visit_id reuses an existing
    # visit) and writes the current list again — avoids duplicating if
    # the technician corrects/resends the record.
    await conn.execute("delete from visit_products where visit_id = $1", visit_id)
    for product in products_used or []:
        name = product.get("nome")
        quantity = product.get("quantidade")
        unit = product.get("unidade") or "un"
        if not name or quantity is None:
            continue
        product_row = await conn.fetchrow(
            """insert into products (tenant_id, name, unit)
               values (current_setting('app.tenant_id')::uuid, $1, $2)
               on conflict (tenant_id, lower(name)) do update set name = products.name
               returning id""",
            name, unit,
        )
        await conn.execute(
            """insert into visit_products (tenant_id, visit_id, product_id, quantity)
               values (current_setting('app.tenant_id')::uuid, $1, $2, $3)""",
            visit_id, product_row["id"], quantity,
        )

    products_rows = await conn.fetch(
        """select p.name as nome, p.unit as unidade, vp.quantity as quantidade
           from visit_products vp join products p on p.id = vp.product_id
           where vp.visit_id = $1""",
        visit_id,
    )
    products = [dict(r) for r in products_rows]

    client_row = await conn.fetchrow(
        """select cl.name as nome, cl.phone as telefone
           from pools pi join clients cl on cl.id = pi.client_id
           where pi.id = $1""",
        pool_id,
    )

    # Notifying the final client is an extra, not the main operation —
    # if their number is invalid, their WhatsApp has a problem, or WAHA
    # fails, the already-registered visit (products, checklist, photos)
    # must not be lost because of that. Any failure here becomes
    # "notified: false" in the response, never an exception that
    # propagates and drops the visit record.
    notified = False
    if client_row and client_row["telefone"]:
        try:
            client_whatsapp_id = _to_whatsapp_id(client_row["telefone"])
            summary = _build_client_summary(
                client_row["nome"], visit_date, normalized_checklist, notes, products
            )
            await send_whatsapp_message(client_whatsapp_id, summary)
            for attachment in attachments:
                url = presign(attachment["key"])
                if attachment["mimetype"].startswith("image/"):
                    await send_whatsapp_image(client_whatsapp_id, url)
                else:
                    filename = attachment["key"].rsplit("/", 1)[-1]
                    await send_whatsapp_file(client_whatsapp_id, url, filename)
            notified = True
        except Exception as err:  # noqa: BLE001 — see comment above
            print(f"falha ao notificar cliente final da visita {visit_id}: {err}")

    return {
        "visit_id": str(visit_id),
        "visit_date": visit_date.isoformat(),
        "attachments": len(attachment_keys),
        "client_notified": notified,
    }


async def list_recent_visits(
    run_context: RunContext,
    pool_nickname_or_client: str | None = None,
    days: int = 30,
) -> list[dict]:
    """Lists recently completed visits (default last 30 days), newest first.
    Use to find the visit_id before update_visit/cancel_visit/
    view_visit_photos. Filter by pool_nickname_or_client (partial match)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    rows = await conn.fetch(
        """select v.id as visit_id, v.visit_date, v.checklist, v.notes,
                  pi.nickname as pool, cl.name as client
           from visits v
           join pools pi on pi.id = v.pool_id
           join clients cl on cl.id = pi.client_id
           where v.status = 'completed'
             and v.visit_date >= now() - make_interval(days => $1)
             and ($2::text is null or pi.nickname ilike $2 or cl.name ilike $2)
           order by v.visit_date desc
           limit 10""",
        days, f"%{pool_nickname_or_client}%" if pool_nickname_or_client else None,
    )
    return [dict(r) for r in rows]


async def view_visit_photos(visit_id: str, run_context: RunContext) -> dict:
    """Resends to the technician, via WhatsApp, the attachments of a
    registered visit (list_recent_visits first for the visit_id). The ONLY
    way to show past attachments — never claim they were sent without
    calling this."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    (send_whatsapp_image,) = run_context.dependencies["send_whatsapp_image"]
    (send_whatsapp_file,) = run_context.dependencies["send_whatsapp_file"]
    whatsapp_id: str = run_context.dependencies["whatsapp_id"]

    row = await conn.fetchrow(
        "select photo_urls from visits where id = $1", visit_id
    )
    if row is None:
        return {"error": "visita não encontrada"}
    photo_urls = row["photo_urls"] or []
    if not photo_urls:
        return {"visit_id": visit_id, "attachments_sent": 0, "warning": "essa visita não tem anexos"}

    sent = 0
    for key in photo_urls:
        url = presign(key)
        filename = key.rsplit("/", 1)[-1]
        mimetype = mimetypes.guess_type(filename)[0] or ""
        if mimetype.startswith("image/"):
            await send_whatsapp_image(whatsapp_id, url)
        else:
            await send_whatsapp_file(whatsapp_id, url, filename)
        sent += 1

    return {"visit_id": visit_id, "attachments_sent": sent}


async def update_visit(
    visit_id: str,
    run_context: RunContext,
    visit_date: str | None = None,
    checklist: dict | None = None,
    notes: str | None = None,
) -> dict:
    """Corrects an already registered visit (list_recent_visits first for the
    visit_id). Only the fields provided are changed. Doesn't notify the
    final client again."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    row = await conn.fetchrow(
        """update visits set
               visit_date = coalesce($2::timestamptz, visit_date),
               checklist = coalesce($3::jsonb, checklist),
               notes = coalesce($4, notes)
           where id = $1 and status = 'completed'
           returning id, visit_date""",
        visit_id, _parse_flexible_date(visit_date),
        json.dumps(normalize_checklist(checklist)) if checklist is not None else None,
        notes,
    )
    if row is None:
        return {"error": "visita não encontrada (ou não está concluída)"}
    return {"visit_id": str(row["id"]), "visit_date": row["visit_date"].isoformat()}


async def cancel_visit(visit_id: str, run_context: RunContext) -> dict:
    """Cancels a visit registered by mistake (marked cancelled, history kept;
    removed from schedule and reports). list_recent_visits first to confirm
    the visit_id."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    row = await conn.fetchrow(
        "update visits set status = 'cancelled' where id = $1 returning id",
        visit_id,
    )
    if row is None:
        return {"error": "visita não encontrada"}
    return {"visit_id": str(row["id"]), "status": "cancelada"}
