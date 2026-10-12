"""Integration test for resolve_pool_id and the tools that use it.

Needs a throwaway Postgres with db/schema.sql applied:
    TEST_DATABASE_URL=postgresql://postgres:t@localhost:5544/postgres \
        python worker/tests/test_resolve_pool.py
"""

import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import asyncpg  # noqa: E402

from confirmation import process_user_reply  # noqa: E402
from tools._shared import resolve_pool_id  # noqa: E402
from tools.billing import pool_parameter_trend, suggest_dosage  # noqa: E402
from tools.pools import deactivate_pool, reactivate_pool, register_pool, update_pool  # noqa: E402
from tools.scheduling import schedule_visit  # noqa: E402


async def main():
    conn = await asyncpg.connect(os.environ["TEST_DATABASE_URL"])
    tx = conn.transaction()
    await tx.start()
    try:
        tenant = await conn.fetchval("insert into tenants (nome) values ('t') returning id")
        await conn.execute("select set_config('app.tenant_id', $1, true)", str(tenant))

        async def client(name, active=True):
            return await conn.fetchval(
                "insert into clients (tenant_id, name, active) values ($1, $2, $3) returning id",
                tenant, name, active)

        async def pool(client_id, nickname=None, active=True):
            return await conn.fetchval(
                "insert into pools (tenant_id, client_id, nickname, active) values ($1, $2, $3, $4) returning id",
                tenant, client_id, nickname, active)

        joao = await client("João Silva")
        joao_pool = await pool(joao, "Principal")
        maria = await client("Maria Souza")
        await pool(maria, "Casa")
        await pool(maria, "Chácara")
        await pool(await client("Pedro Inativo", active=False), "X")
        ana = await client("Ana")
        await pool(ana, "Velha", active=False)

        class FakeRedis:
            def __init__(self):
                self.d = {}

            async def get(self, k):
                return self.d.get(k)

            async def set(self, k, v, ex=None):
                self.d[k] = v

            async def delete(self, k):
                self.d.pop(k, None)

        redis = FakeRedis()
        ctx = SimpleNamespace(dependencies={
            "conn": conn, "redis": redis, "tenant_id": "t", "whatsapp_id": "w"})

        # exactly one active pool -> resolved
        assert await resolve_pool_id(conn, None, "joão") == (str(joao_pool), None), "single match"
        # partial, case-insensitive
        pid, err = await resolve_pool_id(conn, None, "SILVA")
        assert pid == str(joao_pool) and err is None, "ilike"
        # nickname also matches
        pid, err = await resolve_pool_id(conn, None, "principal")
        assert pid == str(joao_pool), "nickname match"
        # two pools -> candidates, no guess
        pid, err = await resolve_pool_id(conn, None, "maria")
        assert pid is None and len(err["candidates"]) == 2, err
        # inactive client / inactive pool / unknown -> not found
        for name in ("pedro", "ana", "zzz"):
            pid, err = await resolve_pool_id(conn, None, name)
            assert pid is None and "candidates" not in err, (name, err)
        # explicit pool_id passes through; nothing given -> error
        assert await resolve_pool_id(conn, "abc", None) == ("abc", None)
        assert (await resolve_pool_id(conn, None, None))[0] is None

        # the tools themselves
        r = await schedule_visit("2026-10-15", ctx, client_name="joão", recurrence_type="weekly")
        assert r["occurrences_created"] == 12, r
        n = await conn.fetchval("select count(*) from visits where pool_id = $1", joao_pool)
        assert n == 12, n
        r = await schedule_visit("2026-10-15", ctx, client_name="maria")
        assert "candidates" in r, r
        r = await update_pool(ctx, client_name="joão", monthly_fee=299)
        assert float(r["monthly_fee"]) == 299, r
        r = await update_pool(ctx, client_name="zzz", monthly_fee=1)
        assert "error" in r, r
        await conn.execute(
            """insert into visits (tenant_id, pool_id, status, visit_date, checklist)
               values ($1, $2, 'completed', now(), '{"ph": 7.2}')""",
            tenant, joao_pool)
        r = await pool_parameter_trend(ctx, client_name="joão")
        assert "error" not in r, r
        r = await pool_parameter_trend(ctx, client_name="maria")
        assert "candidates" in r, r
        r = await suggest_dosage(ctx, client_name="zzz")
        assert "error" in r and "nenhuma piscina" in r["error"], r
        r = await deactivate_pool(ctx, client_name="joão")
        assert r.get("awaiting_confirmation"), r  # nothing executed yet
        await process_user_reply(redis, "t", "w", "sim")
        r = await deactivate_pool(ctx, client_name="joão")
        assert r["status"] == "inativada", r
        r = await deactivate_pool(ctx, client_name="joão")  # already inactive
        assert "error" in r, r
        r = await reactivate_pool(ctx, client_name="joão")
        assert r["status"] == "reativada", r
        r = await reactivate_pool(ctx, client_name="joão")  # already active
        assert "error" in r, r
        r = await reactivate_pool(ctx, client_name="ana")  # inactive pool, active client
        assert r["status"] == "reativada", r
        r = await register_pool(ctx, client_name="pedro")  # inactive client
        assert "error" in r and "candidates" not in r, r
        r = await register_pool(ctx, client_name="joão", nickname="Nova", volume_liters=30000)
        assert "pool_id" in r, r
        r = await register_pool(ctx, client_name="a")  # matches several clients
        assert "candidates" in r, r
        print("OK — all resolve_pool_id / schedule_visit / update_pool checks passed")
    finally:
        await tx.rollback()
        await conn.close()


asyncio.run(main())
