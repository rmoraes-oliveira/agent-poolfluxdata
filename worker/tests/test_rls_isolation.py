"""Garante que o papel do agente (poolflux_app) respeita o RLS: um técnico não vê nem altera dados de outro,
nem esquecendo o filtro de tenant na consulta. Banco descartável com db/schema.sql (ver test_journal.py);
tudo numa transação desfeita:
    TEST_DATABASE_URL=postgresql://postgres:t@localhost:5544/postgres python worker/tests/test_rls_isolation.py
"""

import asyncio
import os

import asyncpg


async def main():
    conn = await asyncpg.connect(os.environ["TEST_DATABASE_URL"])
    tx = conn.transaction()
    await tx.start()
    try:
        a = str(await conn.fetchval("insert into tenants (nome) values ('A') returning id"))
        b = str(await conn.fetchval("insert into tenants (nome) values ('B') returning id"))
        # Como superusuário (o que o agente usava antes) o RLS não vale: é o defeito que isto previne.
        await conn.execute("insert into clients (tenant_id, name) values ($1, 'cliente-A'), ($2, 'cliente-B')", a, b)
        assert await conn.fetchval("select count(*) from clients") == 2

        await conn.execute("set local role poolflux_app")
        assert not await conn.fetchval("select rolsuper or rolbypassrls from pg_roles where rolname = current_user")

        await conn.execute("select set_config('app.tenant_id', $1, true)", a)
        # Consultas SEM filtro de tenant, como as do agente e dos comandos, só enxergam o próprio técnico.
        assert [r["name"] for r in await conn.fetch("select name from clients")] == ["cliente-A"]
        assert await conn.fetchval("select count(*) from charges") == 0
        # Alterar ou apagar sem filtro não alcança o outro técnico.
        assert await conn.execute("update clients set name = 'x'") == "UPDATE 1"
        assert await conn.execute("delete from clients") == "DELETE 1"
        # Inserir como se fosse o outro técnico é barrado.
        try:
            async with conn.transaction():
                await conn.execute("insert into clients (tenant_id, name) values ($1, 'invasor')", b)
            raise AssertionError("inserção em outro tenant não foi barrada")
        except asyncpg.InsufficientPrivilegeError:
            pass

        # Sem tenant definido, nada aparece (falha fechada), em vez de aparecer tudo.
        await conn.execute("select set_config('app.tenant_id', '', true)")
        try:
            async with conn.transaction():  # savepoint: o erro não pode abortar o resto do teste
                n = await conn.fetchval("select count(*) from clients")
            assert n == 0, n
        except (asyncpg.DataError, asyncpg.InvalidTextRepresentationError):
            pass  # erro de uuid vazio também é uma falha fechada

        # Funções estreitas do dono funcionam para o papel restrito.
        assert await conn.fetchval("select wrote_recently('5500000000000@c.us')") is False
        await conn.fetchval("select purge_change_log(90)")
        # E o papel não alcança tabelas de cadastro.
        try:
            async with conn.transaction():
                await conn.fetch("select * from onboarding_otps")
            raise AssertionError("o papel do agente leu onboarding_otps")
        except asyncpg.InsufficientPrivilegeError:
            pass
        print("OK — RLS isolation checks passed")
    finally:
        await tx.rollback()
        await conn.close()


asyncio.run(main())
