"""Integration test for register_visit resolving the pool from client_name.

Needs a throwaway Postgres with db/schema.sql applied (see
test_resolve_pool.py). Redis and the WhatsApp senders are stubbed.
    TEST_DATABASE_URL=postgresql://postgres:t@localhost:5544/postgres \
        python worker/tests/test_register_visit.py
"""

import asyncio
import os
import sys
from types import SimpleNamespace

# worker/media.py reads these at import time; none are used here.
for key in ("WAHA_BASE_URL", "WAHA_API_KEY", "S3_ENDPOINT_URL", "S3_ACCESS_KEY",
            "S3_SECRET_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "REDIS_URL"):
    os.environ.setdefault(key, "http://x" if key.endswith("URL") else "x")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import asyncpg  # noqa: E402

from tools.scheduling import schedule_visit  # noqa: E402
from tools.visits import register_visit  # noqa: E402


class FakeRedis:
    async def lrange(self, *_):
        return []

    async def delete(self, *_):
        return 0


async def main():
    conn = await asyncpg.connect(os.environ["TEST_DATABASE_URL"])
    tx = conn.transaction()
    await tx.start()
    try:
        tenant = await conn.fetchval("insert into tenants (nome) values ('t') returning id")
        await conn.execute("select set_config('app.tenant_id', $1, true)", str(tenant))

        async def client(name, phone=None):
            return await conn.fetchval(
                "insert into clients (tenant_id, name, phone) values ($1, $2, $3) returning id",
                tenant, name, phone)

        async def pool(client_id, nickname):
            return await conn.fetchval(
                "insert into pools (tenant_id, client_id, nickname) values ($1, $2, $3) returning id",
                tenant, client_id, nickname)

        joao_pool = await pool(await client("João Silva", "11988887777"), "Principal")
        maria = await client("Maria Souza")
        await pool(maria, "Casa")
        await pool(maria, "Chácara")

        sent = []

        async def send_message(to, text):
            sent.append((to, text))

        async def noop(*_):
            return None

        ctx = SimpleNamespace(dependencies={
            "conn": conn, "redis": FakeRedis(), "pending_media_key": "k",
            "send_whatsapp_message": (send_message,),
            "send_whatsapp_image": (noop,), "send_whatsapp_file": (noop,),
        })

        # client_name resolves the pool, checklist and products are saved,
        # and the final client is notified.
        r = await register_visit(
            ctx, client_name="joão", checklist={"ph": 7.2, "cloro": 1.5},
            products_used=[{"nome": "Cloro granulado", "quantidade": 400, "unidade": "g"}])
        assert "visit_id" in r and r["client_notified"] is True, r
        row = await conn.fetchrow(
            "select pool_id, status, checklist from visits where id = $1::uuid", r["visit_id"])
        assert row["pool_id"] == joao_pool and row["status"] == "completed", row
        assert '"cloro_livre"' in str(row["checklist"]), row["checklist"]  # synonym normalised
        assert await conn.fetchval(
            "select count(*) from visit_products where visit_id = $1::uuid", r["visit_id"]) == 1
        assert sent and sent[0][0] == "5511988887777@c.us", sent

        # ambiguous client -> candidates, nothing written
        before = await conn.fetchval("select count(*) from visits")
        r = await register_visit(ctx, client_name="maria", checklist={"ph": 7})
        assert "candidates" in r and len(r["candidates"]) == 2, r
        r = await register_visit(ctx, client_name="zzz")
        assert "error" in r and "candidates" not in r, r
        r = await register_visit(ctx)
        assert "error" in r, r
        assert await conn.fetchval("select count(*) from visits") == before

        # repeating with the chosen pool_id works
        chosen = (await register_visit(ctx, client_name="maria"))["candidates"][0]["pool_id"]
        r = await register_visit(ctx, pool_id=chosen, checklist={"ph": 7})
        assert "visit_id" in r, r

        # completes a scheduled entry resolved by client_name
        s = await schedule_visit("2026-10-15", ctx, client_name="joão")
        r = await register_visit(ctx, client_name="joão", scheduled_visit_id=s["visit_id"])
        assert r["visit_id"] == s["visit_id"], r
        assert await conn.fetchval(
            "select status from visits where id = $1::uuid", s["visit_id"]) == "completed"

        print("OK — register_visit client_name checks passed")
    finally:
        await tx.rollback()
        await conn.close()


asyncio.run(main())
