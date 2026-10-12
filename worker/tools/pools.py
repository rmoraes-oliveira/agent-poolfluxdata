import asyncpg
from agno.run.base import RunContext

from confirmation import require_confirmation

from ._shared import resolve_client_id, resolve_pool_id


async def search_client_pools(
    run_context: RunContext,
    client_name: str | None = None,
    client_id: str | None = None,
    include_inactive: bool = False,
) -> list[dict]:
    """Lists a client's pools (by client_name, partial, or client_id); active only by default. Not needed before register_visit, schedule_visit or the pool tools."""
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
    """Registers a pool for an existing client: pass client_name directly (no search_client first); use client_id only for a client just created with register_client.
    monthly_fee is optional, but without it (and the client's billing_day) the pool skips automatic monthly billing: ask if they want to set it now. billing_day belongs to the client."""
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
    """Updates an ACTIVE pool; only the fields provided change. The billing day belongs to the client: use update_client."""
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
    """Deactivates a pool (history kept; hidden from searches and schedule; leaves automatic monthly billing)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    pool_id, resolve_error = await resolve_pool_id(conn, pool_id, client_name, active=True)
    if resolve_error:
        return resolve_error
    info = await conn.fetchrow(
        """select p.nickname, cl.name from pools p
           join clients cl on cl.id = p.client_id where p.id = $1""",
        pool_id,
    )
    if info is None:
        return {"error": "piscina não encontrada"}
    pending = await require_confirmation(
        run_context,
        "deactivate_pool",
        {"pool_id": str(pool_id)},
        f"Inativar a piscina {info['nickname'] or ''} de {info['name']} "
        f"(sai da agenda e da cobrança mensal automática).",
    )
    if pending:
        return pending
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
    """Reactivates a pool (back in searches, schedule and automatic monthly billing if monthly_fee and the client's billing_day are set)."""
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
