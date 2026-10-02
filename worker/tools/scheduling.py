from datetime import timedelta

import asyncpg
from agno.run.base import RunContext
from dateutil.relativedelta import relativedelta

from ._shared import _parse_flexible_date, resolve_pool_id

# How many future occurrences to generate at once when scheduling a
# recurring visit — same idea as poolsync (which generates a fixed batch
# instead of generating on demand): avoids needing to run a periodic job
# just to keep the schedule filled, at the cost of generating more rows
# than will be used if the technician cancels the recurrence before the
# end of the batch.
_RECURRENCE_OCCURRENCES = {"weekly": 12, "biweekly": 12, "monthly": 6}


def _occurrence_n(initial_date, recurrence_type: str, n: int):
    """Date of the n-th occurrence (n=0 is initial_date itself), always
    calculated from the ROOT date — not incrementing from the previous
    occurrence. This matters for "monthly": incrementing from
    the previous one would make a series started on 31/jan fall on
    28/fev and then get stuck on day 28 forever (28/mar, 28/abr...),
    because relativedelta never "recovers" the original day once
    adjusted. Calculating always from the root, each month tries to go
    back to day 31 (30/abr, 31/mai...) whenever that month allows it.
    """
    if recurrence_type == "weekly":
        return initial_date + timedelta(weeks=n)
    if recurrence_type == "biweekly":
        return initial_date + timedelta(weeks=2 * n)
    if recurrence_type == "monthly":
        return initial_date + relativedelta(months=n)
    raise ValueError(f"recurrence_type inválido: {recurrence_type}")


async def schedule_visit(
    scheduled_date: str,
    run_context: RunContext,
    client_name: str | None = None,
    pool_id: str | None = None,
    recurrence_type: str | None = None,
) -> dict:
    """Schedules a future visit. Pass client_name (as mentioned NOW) — the
    pool is resolved automatically; if several match you get candidates
    back, then repeat with pool_id. No lookup needed first. scheduled_date in ISO format
    ("2026-10-15T14:00:00" or "2026-10-15" for all-day). With
    recurrence_type ("weekly", "biweekly" or "monthly") the next occurrences
    are generated automatically."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    pool_id, resolve_error = await resolve_pool_id(conn, pool_id, client_name)
    if resolve_error:
        return resolve_error

    initial_date = _parse_flexible_date(scheduled_date)

    row = await conn.fetchrow(
        """insert into visits (tenant_id, pool_id, status, scheduled_date, recurrence_type)
           values (current_setting('app.tenant_id')::uuid, $1, 'scheduled', $2, $3)
           returning id""",
        pool_id, initial_date, recurrence_type,
    )
    root_visit_id = row["id"]

    occurrences_created = 1
    if recurrence_type:
        for n in range(1, _RECURRENCE_OCCURRENCES[recurrence_type]):
            occurrence_date = _occurrence_n(initial_date, recurrence_type, n)
            await conn.execute(
                """insert into visits
                       (tenant_id, pool_id, status, scheduled_date, recurrence_origin_id)
                   values (current_setting('app.tenant_id')::uuid, $1, 'scheduled', $2, $3)""",
                pool_id, occurrence_date, root_visit_id,
            )
            occurrences_created += 1

    return {
        "visit_id": str(root_visit_id),
        "scheduled_date": initial_date.isoformat(),
        "recurrence_type": recurrence_type,
        "occurrences_created": occurrences_created,
    }


async def list_schedule(
    run_context: RunContext,
    days: int = 7,
) -> list[dict]:
    """Lists scheduled (not yet completed) visits for the next N days
    (default 7), ordered by date. Use so the technician knows which
    pools to visit on each day."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    rows = await conn.fetch(
        """select v.id as visit_id, v.scheduled_date, pi.nickname as pool,
                  cl.name as client, cl.address
           from visits v
           join pools pi on pi.id = v.pool_id
           join clients cl on cl.id = pi.client_id
           where v.status = 'scheduled'
             and pi.active and cl.active
             and v.scheduled_date between now() and now() + make_interval(days => $1)
           order by v.scheduled_date""",
        days,
    )
    return [dict(r) for r in rows]
