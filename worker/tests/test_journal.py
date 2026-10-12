"""Integration test of the change journal + undo against a throwaway Postgres with db/schema.sql applied
(see test_register_visit.py). Everything runs in one transaction that is rolled back at the end:
    TEST_DATABASE_URL=postgresql://postgres:t@localhost:5544/postgres python worker/tests/test_journal.py
"""

import asyncio
import os
import sys
from types import SimpleNamespace

for key in ("WAHA_BASE_URL", "WAHA_API_KEY", "S3_ENDPOINT_URL", "S3_ACCESS_KEY",
            "S3_SECRET_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "REDIS_URL"):
    os.environ.setdefault(key, "http://x" if key.endswith("URL") else "x")
os.environ.setdefault("APP_URL", "http://localhost")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import asyncpg  # noqa: E402

import tools.billing as tb  # noqa: E402
from confirmation import process_user_reply  # noqa: E402
from journal import journaled  # noqa: E402
from tools.clients import register_client, update_client  # noqa: E402
from tools.history import list_recent_actions, undo_last_action  # noqa: E402
from tools.pools import register_pool  # noqa: E402
from tools.visits import cancel_visit, register_visit  # noqa: E402


class FakeRedis:
    def __init__(self):
        self.store = {}

    async def lrange(self, *_):
        return []

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key] = value

    async def delete(self, *keys):
        for k in keys:
            self.store.pop(k, None)
        return 0


async def noop(*_):
    return None


async def main():
    conn = await asyncpg.connect(os.environ["TEST_DATABASE_URL"])
    tx = conn.transaction()
    await tx.start()
    try:
        tenant = str(await conn.fetchval("insert into tenants (nome) values ('t') returning id"))
        await conn.execute("select set_config('app.tenant_id', $1, true)", tenant)
        redis = FakeRedis()
        ctx = SimpleNamespace(dependencies={
            "conn": conn, "redis": redis, "tenant_id": tenant, "whatsapp_id": "w1", "pending_media_key": "k",
            "send_whatsapp_message": (noop,), "send_whatsapp_image": (noop,), "send_whatsapp_file": (noop,)})
        yes = lambda: process_user_reply(redis, tenant, "w1", "sim")  # noqa: E731

        n = lambda sql, *a: conn.fetchval(sql, *a)  # noqa: E731
        logs = lambda: n("select count(*) from change_log")  # noqa: E731
        phone_of = lambda cid: n("select phone from clients where id = $1::uuid", cid)  # noqa: E731

        j_register_client = journaled(register_client)
        j_update_client = journaled(update_client)
        j_register_pool = journaled(register_pool)
        j_register_visit = journaled(register_visit)
        j_cancel_visit = journaled(cancel_visit)

        # ── 1) cadastro registra a ação e o INSERT; fora de uma ação o gatilho não registra ──────────
        c = await j_register_client(name="Maria Souza", run_context=ctx, phone="11911111111")
        cid = c["client_id"]
        assert await n("select count(*) from agent_actions where tool = 'register_client'") == 1
        ch = await conn.fetchrow("select table_name, op, after from change_log")
        assert (ch["table_name"], ch["op"]) == ("clients", "INSERT")
        assert await n("select current_setting('app.action_id', true)") in ("", None), "marcador limpo depois da ferramenta"
        before = await logs()
        await conn.execute("insert into clients (tenant_id, name) values ($1::uuid, 'Direto')", tenant)  # sem ação
        await conn.execute("update clients set notes = 'x' where name = 'Direto'")
        assert await logs() == before, "mudança fora de uma ação do agente não entra no diário"

        # ── 2) alterar -> desfazer pede confirmação, mostra o que reverte e só então reverte ──────────
        await j_update_client(cid, run_context=ctx, phone="22922222222")
        assert await phone_of(cid) == "22922222222"
        r = await undo_last_action(ctx)
        assert r["awaiting_confirmation"] and "alteração de cliente" in r["confirmation_message"], r
        assert "alterou cliente Maria Souza (telefone)" in r["confirmation_message"]
        assert await phone_of(cid) == "22922222222", "ainda não desfez"
        await yes()
        r = await undo_last_action(ctx)
        assert r["undone"] is True and r["reverted"] == ["alterou cliente Maria Souza (telefone)"], r
        assert await phone_of(cid) == "11911111111", "telefone restaurado"
        assert await n("select count(*) from agent_actions where tool = 'undo'") == 1 and await n("select undone_at is not null from agent_actions where tool = 'update_client'")

        # o desfazer não aparece na lista; a ação desfeita aparece marcada
        listed = await list_recent_actions(ctx)
        assert [a["action"] for a in listed] == ["alteração de cliente", "cadastro de cliente"], listed
        assert listed[0]["undone"] is True and listed[1]["undone"] is False
        assert listed[1]["changes"] == ["criou cliente Maria Souza"]

        # ── 3) desfazer o cadastro (nada depende do cliente) apaga a linha ───────────────────────────
        await undo_last_action(ctx); await yes()
        r = await undo_last_action(ctx)
        assert r["undone"] and await n("select count(*) from clients where id = $1::uuid", cid) == 0, r
        r = await undo_last_action(ctx)
        assert "error" in r and "nenhuma ação" in r["error"], "só havia o que desfazer; agora nada"

        # ── 4) conflito: alguém mexeu na linha depois -> recusa, sem perder o dado novo ──────────────
        c = await j_register_client(name="Ana Lima", run_context=ctx, phone="33933333333")
        cid2 = c["client_id"]
        await j_update_client(cid2, run_context=ctx, phone="44944444444")
        await conn.execute("update clients set phone = '55955555555' where id = $1::uuid", cid2)  # fora do agente (painel/scheduler)
        await undo_last_action(ctx); await yes()
        r = await undo_last_action(ctx)
        assert "error" in r and "foi alterado" in r["error"], r
        assert await phone_of(cid2) == "55955555555", "dado mais novo preservado"
        assert await n("select undone_at is null from agent_actions where tool = 'update_client' order by seq desc limit 1"), "ação continua desfazível"

        # ── 5) visita com produtos: desfazer remove visita, produtos aplicados e o produto novo do catálogo ──
        pool = await conn.fetchval("insert into pools (tenant_id, client_id, nickname) values ($1::uuid, $2::uuid, 'Casa') returning id", tenant, cid2)
        await conn.execute("update agent_actions set undone_at = now() where tool = 'update_client'")  # tira do caminho
        counts = lambda: conn.fetchrow("select (select count(*) from visits) v, (select count(*) from visit_products) vp, (select count(*) from products) p")  # noqa: E731
        base = dict(await counts())
        v = await j_register_visit(run_context=ctx, pool_id=str(pool), checklist={"ph": 7.2},
                                   products_used=[{"nome": "Cloro granulado", "quantidade": 400, "unidade": "g"}])
        assert "visit_id" in v and dict(await counts()) == {"v": base["v"] + 1, "vp": base["vp"] + 1, "p": base["p"] + 1}
        r = await undo_last_action(ctx)
        assert "registro de visita" in r["confirmation_message"] and "1 produto(s) aplicado(s)" in r["confirmation_message"], r
        await yes()
        r = await undo_last_action(ctx)
        assert r["undone"] and dict(await counts()) == base, (r, dict(await counts()))

        # ── 6) cancelar visita e desfazer ────────────────────────────────────────────────────────────
        vid = await conn.fetchval("insert into visits (tenant_id, pool_id, status, scheduled_date) values ($1::uuid, $2::uuid, 'scheduled', now() + interval '2 days') returning id", tenant, pool)
        await j_cancel_visit(str(vid), ctx); await yes()
        await j_cancel_visit(str(vid), ctx)
        assert await n("select status from visits where id = $1", vid) == "cancelled"
        await undo_last_action(ctx); await yes()
        r = await undo_last_action(ctx)
        assert r["undone"] and await n("select status from visits where id = $1", vid) == "scheduled"

        # ── 7) cascata: desfazer o cadastro do cliente apagaria a piscina que depende dele -> recusa ────
        c3 = await j_register_client(name="Carlos", run_context=ctx)
        p3 = await j_register_pool(run_context=ctx, client_id=c3["client_id"], nickname="Chácara")
        assert "pool_id" in p3, p3
        await conn.execute("update agent_actions set undone_at = now() where tool = 'register_pool'")  # só o cadastro do cliente sobra
        await undo_last_action(ctx); await yes()
        undo_rows = await n("select count(*) from agent_actions where tool = 'undo'")
        r = await undo_last_action(ctx)
        assert "error" in r and "outros registros" in r["error"] and "pools" in r["error"], r
        assert await n("select count(*) from clients where id = $1::uuid", c3["client_id"]) == 1, "cliente continua lá"
        assert await n("select count(*) from pools where id = $1::uuid", p3["pool_id"]) == 1, "piscina NÃO foi levada junto"
        assert await n("select count(*) from agent_actions where tool = 'undo'") == undo_rows, "o desfazer recusado não deixa registro"
        assert await n("select count(*) from change_log where action_id in (select id from agent_actions where tool = 'undo') and op = 'DELETE' and table_name = 'pools'") == 0, "a cascata foi desfeita junto"

        # ── 8) cobrança paga: baixa e desfazer devolve ao estado anterior ────────────────────────────
        async def no_expire(_):
            return True
        tb.expire_payment_link = no_expire
        chg = await conn.fetchval("""insert into charges (tenant_id, client_id, amount, status, due_date, stripe_checkout_session_id)
                                     values ($1::uuid, $2::uuid, 280, 'overdue', current_date, 'cs_test_1') returning id""", tenant, cid2)
        j_mark = journaled(tb.mark_charge_paid)
        await j_mark("Ana", "pix", ctx); await yes()
        r = await j_mark("Ana", "pix", ctx)
        assert r["paid"] and await n("select status from charges where id = $1", chg) == "paid"
        r = await undo_last_action(ctx)
        assert "desativado" in r["confirmation_message"], "avisa do efeito que não volta"
        await yes()
        r = await undo_last_action(ctx)
        row = await conn.fetchrow("select status, paid_at, payment_method from charges where id = $1", chg)
        assert r["undone"] and "not_undone" in r and (row["status"], row["paid_at"], row["payment_method"]) == ("overdue", None, None), (r, dict(row))

        # ── 9) criar link de pagamento no Stripe: NÃO desfaz (apagar a linha deixaria o link pagável) ──
        async def charge_client(run_context):
            cid_ = await run_context.dependencies["conn"].fetchval(
                """insert into charges (tenant_id, client_id, amount, status) values ($1::uuid, $2::uuid, 99, 'pending') returning id""",
                tenant, cid2)
            return {"charge_id": str(cid_), "payment_link": "https://stripe/x"}
        await journaled(charge_client)(run_context=ctx)
        r = await undo_last_action(ctx)
        assert "error" in r and "Stripe" in r["error"] and "awaiting_confirmation" not in r, r
        assert await n("select count(*) from charges where amount = 99") == 1

        # ── 10) ferramenta que não muda nada (consulta, erro, pedido de confirmação) não deixa ação ──────
        before_actions = await n("select count(*) from agent_actions")
        await j_update_client("00000000-0000-0000-0000-000000000000", run_context=ctx, phone="1")   # cliente inexistente
        await j_cancel_visit(str(vid), ctx)                                                         # só pede confirmação
        assert await n("select count(*) from agent_actions") == before_actions, "ações vazias são descartadas"

        # ── 11) janela de 24 h ───────────────────────────────────────────────────────────────────────
        await conn.execute("update agent_actions set created_at = now() - interval '2 days' where undone_at is null")
        r = await undo_last_action(ctx)
        assert "error" in r and "24 horas" in r["error"], r

        print("OK — change journal + undo checks passed")
    finally:
        await tx.rollback()
        await conn.close()


asyncio.run(main())
