import asyncpg
from agno.run.base import RunContext

from ._shared import resolve_client_id, resolve_pool_id


async def search_client_pools(
    run_context: RunContext,
    client_name: str | None = None,
    client_id: str | None = None,
    include_inactive: bool = False,
) -> list[dict]:
    """Lists a client's pools (by client name, partial match, or client_id).
    Use to show a client's pools. NOT needed before register_visit,
    schedule_visit or the pool update/deactivate/reactivate tools (they
    resolve the pool from client_name). Only active pools by default."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    rows = await conn.fetch(
        """select pi.id as pool_id, pi.nickname, pi.volume_liters,
                  pi.monthly_fee, pi.active, cl.name as client, cl.billing_day
           from pools pi
           join clients cl on cl.id = pi.client_id
           where (pi.active or $1)
             and ($2::text is null or cl.name ilike $2)
             and ($3::uuid is null or cl.id = $3)
           order by cl.name
           limit 10""",
        include_inactive, f"%{client_name}%" if client_name else None, client_id,
    )
    return [dict(r) for r in rows]


async def register_pool(
    run_context: RunContext,
    client_name: str | None = None,
    client_id: str | None = None,
    nickname: str | None = None,
    volume_liters: float | None = None,
    treatment_type: str | None = None,
    monthly_fee: float | None = None,
) -> dict:
    """Registers a pool for an existing client. Pass client_name (as mentioned
    NOW) — the client is resolved automatically; if several match you get
    candidates back, then repeat with client_id. For a client just created
    with register_client, use the returned client_id.

    monthly_fee is optional, but without it (and the client's billing_day)
    the pool won't enter automatic monthly billing — ask the technician if
    they want to set it now. billing_day belongs to the client, not the pool."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    client_id, resolve_error = await resolve_client_id(conn, client_id, client_name)
    if resolve_error:
        return resolve_error
    row = await conn.fetchrow(
        """insert into pools
               (tenant_id, client_id, nickname, volume_liters, treatment_type,
                monthly_fee)
           values (current_setting('app.tenant_id')::uuid, $1, $2, $3, $4, $5)
           returning id""",
        client_id, nickname, volume_liters, treatment_type, monthly_fee,
    )
    return {"pool_id": str(row["id"]), "nickname": nickname}


async def update_pool(
    run_context: RunContext,
    client_name: str | None = None,
    pool_id: str | None = None,
    nickname: str | None = None,
    volume_liters: float | None = None,
    treatment_type: str | None = None,
    monthly_fee: float | None = None,
) -> dict:
    """Updates an ACTIVE pool. Pass client_name (as mentioned NOW) — the pool
    is resolved automatically; if several match you get candidates back,
    then repeat with pool_id. Only the fields provided are changed. To
    change the billing day use update_client (it belongs to the client)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    pool_id, resolve_error = await resolve_pool_id(conn, pool_id, client_name)
    if resolve_error:
        return resolve_error
    row = await conn.fetchrow(
        """update pools set
               nickname = coalesce($2, nickname),
               volume_liters = coalesce($3, volume_liters),
               treatment_type = coalesce($4, treatment_type),
               monthly_fee = coalesce($5, monthly_fee)
           where id = $1 and active
           returning id, nickname, volume_liters, monthly_fee""",
        pool_id, nickname, volume_liters, treatment_type, monthly_fee,
    )
    if row is None:
        return {"error": "piscina não encontrada (ou está inativa — use search_client_pools com include_inactive=true para confirmar, e reactivate_pool antes de atualizar se for o caso)"}
    return dict(row)


async def deactivate_pool(
    run_context: RunContext,
    client_name: str | None = None,
    pool_id: str | None = None,
) -> dict:
    """Deactivates a pool (history preserved; stops appearing in searches and
    schedule, and leaves automatic monthly billing). Pass client_name (as mentioned NOW) — the
    pool is resolved automatically; if several match you get candidates
    back, then repeat with pool_id."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    pool_id, resolve_error = await resolve_pool_id(conn, pool_id, client_name, active=True)
    if resolve_error:
        return resolve_error
    row = await conn.fetchrow(
        "update pools set active = false where id = $1 returning id, nickname",
        pool_id,
    )
    if row is None:
        return {"error": "piscina não encontrada"}
    return {"pool_id": str(row["id"]), "nickname": row["nickname"], "status": "inativada"}


async def reactivate_pool(
    run_context: RunContext,
    client_name: str | None = None,
    pool_id: str | None = None,
) -> dict:
    """Reactivates a deactivated pool (back in searches, schedule and
    automatic monthly billing if monthly_fee and the client's billing_day
    are set). Pass client_name (as mentioned NOW) — the
    pool is resolved automatically; if several match you get candidates
    back, then repeat with pool_id."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    pool_id, resolve_error = await resolve_pool_id(conn, pool_id, client_name, active=False)
    if resolve_error:
        return resolve_error
    row = await conn.fetchrow(
        "update pools set active = true where id = $1 returning id, nickname",
        pool_id,
    )
    if row is None:
        return {"error": "piscina não encontrada"}
    return {"pool_id": str(row["id"]), "nickname": row["nickname"], "status": "reativada"}
