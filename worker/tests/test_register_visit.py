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

from confirmation import process_user_reply  # noqa: E402
from tools.scheduling import schedule_visit  # noqa: E402
from tools.visits import register_visit, update_visit  # noqa: E402


class FakeRedis:
    """Fila de fotos (lrange/delete) + o que a confirmação em código usa (get/set/delete)."""

    def __init__(self):
        self.media, self.store, self.deleted = [], {}, []

    async def lrange(self, *_):
        return list(self.media)

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key] = value

    async def delete(self, key):
        self.deleted.append(key)
        self.store.pop(key, None)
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

        redis = FakeRedis()
        ctx = SimpleNamespace(dependencies={
            "conn": conn, "redis": redis, "pending_media_key": "k", "tenant_id": str(tenant), "whatsapp_id": "w1",
            "send_whatsapp_message": (send_message,),
            "send_whatsapp_image": (noop,), "send_whatsapp_file": (noop,),
        })

        # Padrão: o assistente NÃO escreve para o cliente final (o técnico precisa ligar).
        r = await register_visit(ctx, client_name="joão", checklist={"ph": 7})
        assert r["client_notified"] is False and r["client_notification"] == "disabled", r
        assert sent == [], sent
        await conn.execute("update tenants set notify_clients = true where id = $1", tenant)

        # client_name resolves the pool, checklist and products are saved,
        # and (com as notificações ligadas) the final client is notified.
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

        # ── validação das leituras ───────────────────────────────────────────────
        count = lambda: conn.fetchval("select count(*) from visits")  # noqa: E731
        sent.clear()
        redis.media = ['{"key": "tenants/x/foto.jpg", "mimetype": "image/jpeg"}']
        before = await count()

        # impossível (pH 72): não grava, sugere 7,2, NÃO consome a fila de fotos e não avisa o cliente
        r = await register_visit(ctx, client_name="joão", checklist={"ph": 72})
        assert "invalid_readings" in r and "7,2" in r["error"] and r["error"].startswith("NÃO registrei"), r
        assert await count() == before and "k" not in redis.deleted and sent == [], (redis.deleted, sent)

        # produto com quantidade impossível: idem
        r = await register_visit(ctx, client_name="joão", checklist={"ph": 7},
                                 products_used=[{"nome": "Cloro", "quantidade": -5, "unidade": "g"}])
        assert "invalid_readings" in r and await count() == before and "k" not in redis.deleted, r

        # atípica (pH 9): pede confirmação, ainda não grava; depois do "sim" grava com as fotos
        r = await register_visit(ctx, client_name="joão", checklist={"ph": 9})
        assert r["awaiting_confirmation"] and "fora do comum" in r["confirmation_message"], r
        assert await count() == before and "k" not in redis.deleted
        r = await register_visit(ctx, client_name="joão", checklist={"ph": 9})  # o modelo não se autoconfirma
        assert r["awaiting_confirmation"] and await count() == before
        await process_user_reply(redis, str(tenant), "w1", "sim")
        r = await register_visit(ctx, client_name="joão", checklist={"ph": 9})
        assert "visit_id" in r and await count() == before + 1, r
        assert "k" in redis.deleted, "agora sim a fila de fotos foi consumida"
        saved = await conn.fetchval("select checklist from visits where id = $1::uuid", r["visit_id"])
        assert '"ph": 9' in str(saved), saved
        redis.media, redis.deleted, sent[:] = [], [], []

        # texto com vírgula é convertido e grava normalmente (sem confirmação)
        r = await register_visit(ctx, client_name="joão", checklist={"ph": "7,4", "cloro_livre": "1,5 ppm"})
        saved = await conn.fetchval("select checklist from visits where id = $1::uuid", r["visit_id"])
        assert '"ph": 7.4' in str(saved) and '"cloro_livre": 1.5' in str(saved), saved
        vid = r["visit_id"]

        # update_visit: impossível não altera; atípica pede confirmação; normal altera
        r = await update_visit(vid, ctx, checklist={"ph": 74})
        assert "invalid_readings" in r and '"ph": 7.4' in str(await conn.fetchval("select checklist from visits where id = $1::uuid", vid))
        r = await update_visit(vid, ctx, checklist={"ph": 5.5})
        assert r["awaiting_confirmation"] and '"ph": 7.4' in str(await conn.fetchval("select checklist from visits where id = $1::uuid", vid))
        await process_user_reply(redis, str(tenant), "w1", "sim")
        r = await update_visit(vid, ctx, checklist={"ph": 5.5})
        assert r["visit_id"] == vid and '"ph": 5.5' in str(await conn.fetchval("select checklist from visits where id = $1::uuid", vid))
        r = await update_visit(vid, ctx, checklist={"ph": 7.2})
        assert r["visit_id"] == vid and '"ph": 7.2' in str(await conn.fetchval("select checklist from visits where id = $1::uuid", vid))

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
