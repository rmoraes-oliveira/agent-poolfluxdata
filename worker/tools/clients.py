import asyncpg
from agno.run.base import RunContext


async def search_client(
    name: str,
    run_context: RunContext,
    include_inactive: bool = False,
) -> list[dict]:
    """Search for a client by name (partial match, case-insensitive). By
    default only returns active clients — pass include_inactive=true if
    the technician explicitly asks for an old/deactivated client."""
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
    """Registers a new client (pool owner). Check search_client first to avoid
    duplicates; register the pool afterwards.

    billing_day (1-28) is the monthly charge day, shared by all the client's
    pools. Optional; ask the technician if they want to set it now."""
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
    """Updates an ACTIVE client (search_client first for the client_id). Only
    the fields provided are changed."""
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
    """Deactivates a client (history preserved; stops appearing in searches).
    Confirm first; usually also deactivates their pools (ask)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    row = await conn.fetchrow(
        "update clients set active = false where id = $1 returning id, name",
        client_id,
    )
    if row is None:
        return {"error": "cliente não encontrado"}
    return {"client_id": str(row["id"]), "name": row["name"], "status": "inativado"}


async def reactivate_client(client_id: str, run_context: RunContext) -> dict:
    """Reactivates a deactivated client. Use search_client with
    include_inactive=true to find the client_id."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    row = await conn.fetchrow(
        "update clients set active = true where id = $1 returning id, name",
        client_id,
    )
    if row is None:
        return {"error": "cliente não encontrado"}
    return {"client_id": str(row["id"]), "name": row["name"], "status": "reativado"}
