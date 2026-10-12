import asyncpg
from agno.run.base import RunContext

from confirmation import require_confirmation
from ficha import fetch_ficha, format_ficha

from ._shared import resolve_client_id


async def search_client(
    name: str,
    run_context: RunContext,
    include_inactive: bool = False,
) -> list[dict]:
    """Find a client by name (partial, case-insensitive). Active only, unless include_inactive=true (the technician explicitly asks for an old/deactivated one)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    rows = await conn.fetch(
        """select id, name, phone, address, billing_day, active from clients
           where name ilike $1 and (active or $2)
           limit 5""",
        f"%{name}%", include_inactive,
    )
    return [dict(r) for r in rows]


async def register_client(
    name: str,
    run_context: RunContext,
    phone: str | None = None,
    address: str | None = None,
    notes: str | None = None,
    billing_day: int | None = None,
) -> dict:
    """Registers a new client. search_client first to avoid duplicates; register the pool afterwards.
    billing_day (1-28) is the monthly charge day for all the client's pools; optional, ask if they want to set it now."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    row = await conn.fetchrow(
        """insert into clients (tenant_id, name, phone, address, notes, billing_day)
           values (current_setting('app.tenant_id')::uuid, $1, $2, $3, $4, $5)
           returning id""",
        name, phone, address, notes, billing_day,
    )
    return {"client_id": str(row["id"]), "name": name}


async def update_client(
    client_id: str,
    run_context: RunContext,
    name: str | None = None,
    phone: str | None = None,
    address: str | None = None,
    notes: str | None = None,
    billing_day: int | None = None,
) -> dict:
    """Updates an ACTIVE client (search_client first for the client_id). Only the fields provided change."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    row = await conn.fetchrow(
        """update clients set
               name = coalesce($2, name),
               phone = coalesce($3, phone),
               address = coalesce($4, address),
               notes = coalesce($5, notes),
               billing_day = coalesce($6, billing_day)
           where id = $1 and active
           returning id, name, phone, address, billing_day""",
        client_id, name, phone, address, notes, billing_day,
    )
    if row is None:
        return {"error": "cliente não encontrado (ou está inativo — use search_client com include_inactive=true para confirmar, e reactivate_client antes de atualizar se for o caso)"}
    return dict(row)


async def deactivate_client(client_id: str, run_context: RunContext) -> dict:
    """Deactivates a client (history kept; hidden from searches). Usually also deactivates their pools (ask)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    name = await conn.fetchval("select name from clients where id = $1", client_id)
    if name is None:
        return {"error": "cliente não encontrado"}
    pending = await require_confirmation(
        run_context,
        "deactivate_client",
        {"client_id": client_id},
        f"Inativar o cliente {name} (o histórico é mantido).",
    )
    if pending:
        return pending
    row = await conn.fetchrow(
        "update clients set active = false where id = $1 returning id, name",
        client_id,
    )
    if row is None:
        return {"error": "cliente não encontrado"}
    return {"client_id": str(row["id"]), "name": row["name"], "status": "inativado"}


async def reactivate_client(client_id: str, run_context: RunContext) -> dict:
    """Reactivates a client; find the client_id with search_client(include_inactive=true)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    row = await conn.fetchrow(
        "update clients set active = true where id = $1 returning id, name",
        client_id,
    )
    if row is None:
        return {"error": "cliente não encontrado"}
    return {"client_id": str(row["id"]), "name": row["name"], "status": "reativado"}


async def client_summary(
    run_context: RunContext,
    client_name: str | None = None,
    client_id: str | None = None,
) -> dict:
    """Client file in ONE call: contact, pools, last visits with readings and trend, next visit and open charges. For "como está a Maria?", "ficha do João", "resumo da Maria". Send `ficha` to the technician exactly as returned (no need for other lookups)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    client_id, error = await resolve_client_id(conn, client_id, client_name)
    if error:
        return error
    data = await fetch_ficha(conn, client_id)
    if data is None:
        return {"error": "cliente não encontrado"}
    return {"ficha": format_ficha(data)}
