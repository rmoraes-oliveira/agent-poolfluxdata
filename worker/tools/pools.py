import asyncpg
from agno.run.base import RunContext


async def search_client_pools(
    run_context: RunContext,
    client_name: str | None = None,
    client_id: str | None = None,
    include_inactive: bool = False,
) -> list[dict]:
    """Lists a client's pools (search by client name, partial match, or
    by client_id if already known). Use before
    update_pool/deactivate_pool/register_visit when you only have the
    client's name and need the pool_id — e.g. "change Maria's pool
    monthly fee" requires finding her pool first. By default only
    returns active pools."""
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
    client_id: str,
    run_context: RunContext,
    nickname: str | None = None,
    volume_liters: float | None = None,
    treatment_type: str | None = None,
    monthly_fee: float | None = None,
) -> dict:
    """Registers a pool for an already existing client (use
    search_client or register_client first to have the client_id).

    monthly_fee is optional, but without it (and without the client's
    billing_day — see register_client/update_client) this pool won't
    enter the automatic monthly billing generation — ask the technician
    if they want to set this up now or leave it for later. billing_day
    belongs to the client, not the pool: a client with multiple pools
    has one consolidated billing cycle."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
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
    pool_id: str,
    run_context: RunContext,
    nickname: str | None = None,
    volume_liters: float | None = None,
    treatment_type: str | None = None,
    monthly_fee: float | None = None,
) -> dict:
    """Updates data for an already registered and ACTIVE pool. Only the
    fields provided are changed — no need to repeat the ones that
    didn't change. To change the billing day, use update_client instead
    (billing_day belongs to the client, not the pool)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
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


async def deactivate_pool(pool_id: str, run_context: RunContext) -> dict:
    """Deactivates a pool (e.g. client stopped using it or switched to a
    different technician just for this pool). Does not erase
    visit/charge history — it just stops appearing in normal
    searches/schedule and stops entering the automatic monthly billing
    generation."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    row = await conn.fetchrow(
        "update pools set active = false where id = $1 returning id, nickname",
        pool_id,
    )
    if row is None:
        return {"error": "piscina não encontrada"}
    return {"pool_id": str(row["id"]), "nickname": row["nickname"], "status": "inativada"}


async def reactivate_pool(pool_id: str, run_context: RunContext) -> dict:
    """Reactivates a pool that was deactivated (goes back to appearing
    in normal searches/schedule and goes back to entering the automatic
    monthly billing generation, if monthly_fee is set on this pool and
    billing_day is set on the client)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    row = await conn.fetchrow(
        "update pools set active = true where id = $1 returning id, nickname",
        pool_id,
    )
    if row is None:
        return {"error": "piscina não encontrada"}
    return {"pool_id": str(row["id"]), "nickname": row["nickname"], "status": "reativada"}
