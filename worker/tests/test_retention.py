"""Teste da exclusão por retenção contra um Postgres descartável com db/schema.sql (ver test_journal.py).
Tudo roda numa transação desfeita no fim:
    TEST_DATABASE_URL=postgresql://postgres:t@localhost:5544/postgres python worker/tests/test_retention.py
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import asyncpg  # noqa: E402

import retention  # noqa: E402


class FakeS3:
    def __init__(self, keys):
        self.keys = list(keys)

    def list_objects_v2(self, Bucket, Prefix):  # noqa: N803
        found = [k for k in self.keys if k.startswith(Prefix)]
        return {"Contents": [{"Key": k} for k in found[:2]]}  # páginas de 2 para exercitar a repetição

    def delete_objects(self, Bucket, Delete):  # noqa: N803
        gone = {o["Key"] for o in Delete["Objects"]}
        self.keys = [k for k in self.keys if k not in gone]


async def main():
    conn = await asyncpg.connect(os.environ["TEST_DATABASE_URL"])
    tx = conn.transaction()
    await tx.start()
    try:
        async def tenant(nome, plano="basico", status="ativo", **cols):
            return str(await conn.fetchval(
                "insert into tenants (nome, plano, status) values ($1, $2, $3) returning id", nome, plano, status))

        velho = await tenant("cancelado-velho", status="ativo")
        recente = await tenant("cancelado-recente", status="ativo")
        ativo = await tenant("ativo")
        teste_velho = await tenant("teste-vencido-velho", plano="trial", status="ativo")
        teste_novo = await tenant("teste-vencido-novo", plano="trial", status="ativo")
        teste_convertido = await tenant("teste-convertido", plano="trial", status="ativo")

        # O gatilho preenche cancelled_at ao virar 'cancelado' e zera ao reativar.
        await conn.execute("update tenants set status='cancelado' where id = any($1::uuid[])", [velho, recente])
        assert await conn.fetchval("select cancelled_at is not null from tenants where id=$1", velho)
        assert await conn.fetchval("select cancelled_at is null from tenants where id=$1", ativo)
        await conn.execute("update tenants set cancelled_at = now() - interval '91 days' where id=$1", velho)
        await conn.execute("update tenants set cancelled_at = now() - interval '10 days' where id=$1", recente)

        await conn.execute("update tenants set status='suspenso', trial_ends_at = now() - interval '100 days' where id=$1", teste_velho)
        await conn.execute("update tenants set status='suspenso', trial_ends_at = now() - interval '5 days' where id=$1", teste_novo)
        await conn.execute("update tenants set status='suspenso', trial_ends_at = now() - interval '100 days', trial_converted_at = now() where id=$1", teste_convertido)

        ids = {str(r["id"]) for r in await retention.find_expired(conn, 90)}
        assert ids == {velho, teste_velho}, ids

        # Reativar zera o prazo.
        await conn.execute("update tenants set status='ativo' where id=$1", velho)
        assert await conn.fetchval("select cancelled_at is null from tenants where id=$1", velho)
        await conn.execute("update tenants set status='cancelado' where id=$1", velho)
        await conn.execute("update tenants set cancelled_at = now() - interval '91 days' where id=$1", velho)

        # Dados do técnico + lead ligado + mídia no armazenamento.
        await conn.execute("select set_config('app.tenant_id', $1, true)", velho)
        await conn.execute("insert into clients (tenant_id, name) values ($1, 'Maria')", velho)
        await conn.execute(
            "insert into leads (nome, whatsapp_id, consent_version, tenant_id) values ('Lead', '5511900000001@c.us', 'v', $1)", velho)
        s3 = FakeS3([f"tenants/{velho}/visitas/{i}.jpg" for i in range(5)] + [f"tenants/{recente}/visitas/x.jpg"])
        removed = retention.delete_media(s3, "b", velho)
        assert removed == 5 and s3.keys == [f"tenants/{recente}/visitas/x.jpg"], (removed, s3.keys)

        await retention.purge_tenant(conn, velho, "cancelado-velho", removed)
        assert await conn.fetchval("select count(*) from tenants where id=$1", velho) == 0
        assert await conn.fetchval("select count(*) from clients where tenant_id=$1", velho) == 0
        assert await conn.fetchval("select count(*) from leads where whatsapp_id='5511900000001@c.us'") == 0
        audit = await conn.fetchrow("select tenant_nome, detail from admin_audit where action='excluir_dados'")
        assert audit["tenant_nome"] == "cancelado-velho" and "5 arquivo" in audit["detail"], dict(audit)
        # Os demais ficam intactos.
        assert await conn.fetchval("select count(*) from tenants where id = any($1::uuid[])", [recente, ativo, teste_novo, teste_convertido]) == 4
        print("OK — retention checks passed")
    finally:
        await tx.rollback()
        await conn.close()


asyncio.run(main())
