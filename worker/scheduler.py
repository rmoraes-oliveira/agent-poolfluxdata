import asyncio
import os
from datetime import date

import asyncpg
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from billing import create_charge_and_generate_link
from waha_client import send_whatsapp_message

DATABASE_URL = os.environ["DATABASE_URL"]

# Horário diário (fuso do container — em produção, garanta TZ=America/Sao_Paulo
# ou equivalente no ambiente, senão isso roda no horário UTC do host).
GERAR_COBRANCAS_HORA = int(os.environ.get("GERAR_COBRANCAS_HORA", "6"))
# Antes do horário comercial, pro técnico ver a agenda do dia já ao
# acordar — não precisa perguntar "minha agenda de hoje" toda manhã.
LEMBRETE_AGENDA_HORA = int(os.environ.get("LEMBRETE_AGENDA_HORA", "7"))
# Mesmo horário do lembrete de agenda, por padrão — uma única "rodada
# matinal" de notificações em vez de espalhar por horários diferentes.
COBRANCAS_ATRASADAS_HORA = int(os.environ.get("COBRANCAS_ATRASADAS_HORA", "7"))


async def gerar_cobrancas_do_dia(db_pool: asyncpg.Pool):
    """Roda 1x/dia: para cada piscina com valor_mensal e dia_cobranca
    preenchidos cujo dia_cobranca é hoje, cria a cobrança do mês — se
    ainda não existir uma para essa piscina neste mês (idempotente,
    então rodar de novo no mesmo dia não duplica).

    Equivalente ao EnsureMonthlyInvoicesJob de um produto similar do
    mesmo nicho: geração automática de fatura recorrente, sem o técnico
    precisar pedir manualmente todo mês.
    """
    hoje = date.today()

    async with db_pool.acquire() as conn:
        # RLS é por conexão (SET app.tenant_id); aqui percorremos todos
        # os tenants ativos, então cada iteração seta o tenant certo
        # antes de tocar nas tabelas com RLS.
        tenants = await conn.fetch("select id from tenants where status = 'ativo'")

    total_criadas = 0
    total_erros = 0

    for tenant_row in tenants:
        tenant_id = str(tenant_row["id"])

        async with db_pool.acquire() as conn:
            await conn.execute("select set_config('app.tenant_id', $1, false)", tenant_id)

            piscinas = await conn.fetch(
                """select pi.id as piscina_id, pi.monthly_fee as valor_mensal, pi.client_id as cliente_id,
                          cl.name as cliente_nome
                   from pools pi
                   join clients cl on cl.id = pi.client_id
                   where cl.billing_day = $1
                     and pi.monthly_fee is not null
                     and not exists (
                         select 1 from charges c
                         where c.pool_id = pi.id
                           and date_trunc('month', c.created_at) = date_trunc('month', now())
                     )""",
                hoje.day,
            )

            for piscina in piscinas:
                try:
                    resultado = await create_charge_and_generate_link(
                        conn,
                        tenant_id,
                        str(piscina["cliente_id"]),
                        piscina["cliente_nome"],
                        float(piscina["valor_mensal"]),
                        pool_id=str(piscina["piscina_id"]),
                    )
                except Exception as err:
                    print(
                        f"scheduler: falha ao gerar cobrança para piscina "
                        f"{piscina['piscina_id']} (tenant {tenant_id}): {err}"
                    )
                    total_erros += 1
                    continue

                if "error" in resultado:
                    # Cobrança criada no banco, mas sem link ainda (ex:
                    # Connect não configurado) — o técnico consegue
                    # gerar o link depois via charge_client/tool.
                    total_erros += 1
                    continue

                total_criadas += 1

                whatsapp_row = await conn.fetchrow(
                    "select whatsapp_id from tenant_phones where tenant_id = $1 and is_primary = true limit 1",
                    tenant_id,
                )
                if whatsapp_row:
                    await send_whatsapp_message(
                        whatsapp_row["whatsapp_id"],
                        f"💰 Cobrança mensal gerada para {piscina['cliente_nome']}: "
                        f"R$ {float(piscina['valor_mensal']):.2f}\n"
                        f"Link de pagamento: {resultado['payment_link']}",
                    )

    print(
        f"scheduler: gerar_cobrancas_do_dia concluído — "
        f"{total_criadas} cobrança(s) criada(s), {total_erros} erro(s)"
    )


async def enviar_lembrete_agenda_do_dia(db_pool: asyncpg.Pool):
    """Roda 1x/dia de manhã: para cada tenant com visitas agendadas
    (status 'scheduled') para HOJE, manda um resumo da agenda por
    WhatsApp — o técnico não precisa perguntar "minha agenda de hoje"
    todo dia, já recebe proativamente. Tenants sem visita hoje não
    recebem mensagem (evita ruído diário sem necessidade)."""
    async with db_pool.acquire() as conn:
        tenants = await conn.fetch("select id from tenants where status = 'ativo'")

    total_enviados = 0

    for tenant_row in tenants:
        tenant_id = str(tenant_row["id"])

        async with db_pool.acquire() as conn:
            await conn.execute("select set_config('app.tenant_id', $1, false)", tenant_id)

            visitas = await conn.fetch(
                """select v.scheduled_date, pi.nickname, cl.name as client_name, cl.address
                   from visits v
                   join pools pi on pi.id = v.pool_id
                   join clients cl on cl.id = pi.client_id
                   where v.status = 'scheduled'
                     and pi.active and cl.active
                     and v.scheduled_date::date = current_date
                   order by v.scheduled_date""",
            )

            if not visitas:
                continue

            whatsapp_row = await conn.fetchrow(
                "select whatsapp_id from tenant_phones where tenant_id = $1 and is_primary = true limit 1",
                tenant_id,
            )
            if not whatsapp_row:
                continue

            linhas = [f"📅 *Agenda de hoje* — {len(visitas)} visita(s)", ""]
            for v in visitas:
                scheduled = v["scheduled_date"]
                # Visitas agendadas sem horário específico (ex: "agenda
                # pra sexta" sem mencionar hora) ficam com 00:00:00 no
                # banco — mostrar "00:00" seria enganoso (parece meia-
                # noite de verdade). Mostra "Sem horário" nesse caso.
                hora = (
                    "Sem horário"
                    if scheduled.hour == 0 and scheduled.minute == 0
                    else scheduled.strftime("%H:%M")
                )
                # Só mostra o apelido da piscina se existir e for
                # diferente do nome do cliente — evita "Ana Lima (Ana
                # Lima)" quando a piscina não tem apelido cadastrado.
                nome = v["client_name"]
                if v["nickname"] and v["nickname"] != nome:
                    nome = f"{nome} — {v['nickname']}"
                linha = f"🕒 {hora} · {nome}"
                if v["address"]:
                    linha += f" ({v['address']})"
                linhas.append(linha)

            await send_whatsapp_message(whatsapp_row["whatsapp_id"], "\n".join(linhas))
            total_enviados += 1

    print(f"scheduler: enviar_lembrete_agenda_do_dia concluído — {total_enviados} lembrete(s) enviado(s)")


async def marcar_e_notificar_cobrancas_atrasadas(db_pool: asyncpg.Pool):
    """Roda 1x/dia: marca como 'overdue' toda charge 'pending' cujo
    due_date já passou, e manda um resumo consolidado por WhatsApp pro
    técnico — reenviado todo dia enquanto a cobrança continuar sem
    pagamento, pra não deixar esquecer. Tenants sem cobrança atrasada
    não recebem mensagem."""
    async with db_pool.acquire() as conn:
        tenants = await conn.fetch("select id from tenants where status = 'ativo'")

    total_marcadas = 0
    total_notificados = 0

    for tenant_row in tenants:
        tenant_id = str(tenant_row["id"])

        async with db_pool.acquire() as conn:
            await conn.execute("select set_config('app.tenant_id', $1, false)", tenant_id)

            marcadas = await conn.fetch(
                """update charges set status = 'overdue'
                   where status = 'pending' and due_date is not null and due_date < current_date
                   returning id""",
            )
            total_marcadas += len(marcadas)

            atrasadas = await conn.fetch(
                """select c.amount, c.due_date, cl.name as client_name
                   from charges c
                   join clients cl on cl.id = c.client_id
                   where c.status = 'overdue'
                   order by c.due_date""",
            )

            if not atrasadas:
                continue

            whatsapp_row = await conn.fetchrow(
                "select whatsapp_id from tenant_phones where tenant_id = $1 and is_primary = true limit 1",
                tenant_id,
            )
            if not whatsapp_row:
                continue

            linhas = [f"⚠️ *Cobranças atrasadas* — {len(atrasadas)}", ""]
            for c in atrasadas:
                dias_atraso = (date.today() - c["due_date"]).days
                linhas.append(
                    f"🔴 {c['client_name']} — R$ {float(c['amount']):.2f} "
                    f"({dias_atraso} dia(s) de atraso)"
                )

            await send_whatsapp_message(whatsapp_row["whatsapp_id"], "\n".join(linhas))
            total_notificados += 1

    print(
        f"scheduler: marcar_e_notificar_cobrancas_atrasadas concluído — "
        f"{total_marcadas} marcada(s) como atrasada(s), {total_notificados} tenant(s) notificado(s)"
    )


async def main():
    db_pool = await asyncpg.create_pool(DATABASE_URL, min_size=2, max_size=5)

    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        gerar_cobrancas_do_dia,
        trigger=CronTrigger(hour=GERAR_COBRANCAS_HORA, minute=0),
        args=[db_pool],
        id="gerar_cobrancas_do_dia",
        misfire_grace_time=3600,  # tolera até 1h de atraso (container reiniciando etc)
    )
    scheduler.add_job(
        enviar_lembrete_agenda_do_dia,
        trigger=CronTrigger(hour=LEMBRETE_AGENDA_HORA, minute=0),
        args=[db_pool],
        id="enviar_lembrete_agenda_do_dia",
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        marcar_e_notificar_cobrancas_atrasadas,
        trigger=CronTrigger(hour=COBRANCAS_ATRASADAS_HORA, minute=15),
        args=[db_pool],
        id="marcar_e_notificar_cobrancas_atrasadas",
        misfire_grace_time=3600,
    )
    scheduler.start()

    print(
        f"scheduler iniciado — gerar_cobrancas_do_dia roda às {GERAR_COBRANCAS_HORA}:00, "
        f"enviar_lembrete_agenda_do_dia roda às {LEMBRETE_AGENDA_HORA}:00, "
        f"marcar_e_notificar_cobrancas_atrasadas roda às {COBRANCAS_ATRASADAS_HORA}:15"
    )
    await asyncio.Future()  # roda para sempre


if __name__ == "__main__":
    asyncio.run(main())
