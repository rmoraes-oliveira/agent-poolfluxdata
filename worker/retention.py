"""Exclusão dos dados de contas que acabaram (Política de Privacidade, seção 7).

Sem dependência do Agno, como usage.py. O que sai: contas canceladas e testes que venceram sem assinar,
depois de RETENTION_DAYS. Tudo do técnico vai junto (clientes, piscinas, visitas, mensagens, cobranças,
fotos no armazenamento). O que fica: o registro fiscal no Stripe e a trilha de auditoria (sem dados pessoais).
"""

import os

import asyncpg

RETENTION_DAYS = int(os.environ.get("ACCOUNT_RETENTION_DAYS", "90"))

# Cancelada há mais que o prazo, ou teste que venceu sem converter há mais que o prazo. Um teste
# estendido pelo admin tem trial_ends_at no futuro e sai da lista sozinho.
EXPIRED_SQL = """
    select id, nome from tenants
    where (status = 'cancelado' and cancelled_at < now() - make_interval(days => $1))
       or (plano = 'trial' and trial_converted_at is null and status = 'suspenso'
           and trial_ends_at < now() - make_interval(days => $1))
    order by created_at
"""


async def find_expired(conn: asyncpg.Connection, days: int = RETENTION_DAYS) -> list[asyncpg.Record]:
    return await conn.fetch(EXPIRED_SQL, days)


def delete_media(s3, bucket: str, tenant_id: str) -> int:
    """Apaga as fotos do técnico (chaves tenants/<id>/...). Devolve quantos objetos saíram. Lista de novo
    a cada rodada em vez de seguir token de continuação: como cada página é apagada, a próxima listagem
    já começa no que sobrou, e não depende de o token continuar válido depois das exclusões."""
    removed = 0
    while True:
        page = s3.list_objects_v2(Bucket=bucket, Prefix=f"tenants/{tenant_id}/")
        keys = [{"Key": obj["Key"]} for obj in page.get("Contents", [])]
        if not keys:
            return removed
        s3.delete_objects(Bucket=bucket, Delete={"Objects": keys})
        removed += len(keys)


async def purge_tenant(conn: asyncpg.Connection, tenant_id: str, nome: str, media_removed: int) -> None:
    """Registra na auditoria (só o nome e a contagem, sem dado pessoal) e apaga o técnico. O CASCADE leva
    o resto; os pedidos de teste ligados a ele (leads) saem junto, pois guardam nome e WhatsApp."""
    async with conn.transaction():
        await conn.execute(
            "insert into admin_audit (action, tenant_nome, detail, origin) values ('excluir_dados', $1, $2, 'scheduler')",
            nome, f"retenção de {RETENTION_DAYS} dias; {media_removed} arquivo(s) de mídia",
        )
        await conn.execute("delete from leads where tenant_id = $1", tenant_id)
        await conn.execute("delete from tenants where id = $1", tenant_id)
