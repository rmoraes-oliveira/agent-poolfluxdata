import asyncio
import os
from datetime import date

import asyncpg
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

import random

from redis.asyncio import Redis

from alerts import send_ops_alert
from billing import create_charge_and_generate_link
from outbound import pace
import retention
from waha_client import send_whatsapp_message as _send_whatsapp_message

# Redis compartilhado com os workers: o ritmo de envio é coordenado entre processos.
_redis: Redis | None = None


async def send_whatsapp_message(whatsapp_id: str, text: str):
    """Envio proativo ao técnico, espaçado (pista 'tech'): o scheduler dispara dezenas de mensagens
    de uma vez às 7h, e rajada de um número só é o que o WhatsApp mais estranha."""
    await pace(_redis, "tech")
    await _send_whatsapp_message(whatsapp_id, text)

ONBOARDING_URL = os.environ.get("ONBOARDING_URL", "http://localhost:3001/assinar")

# Mesmo texto em volume é sinal clássico de envio em massa: o cabeçalho varia entre mensagens.
_AGENDA_HEADERS = (
    "📅 *Agenda de hoje* — {n} visita(s)",
    "📅 *Sua agenda de hoje* — {n} visita(s)",
    "📅 *Hoje* — {n} visita(s) na agenda",
)
_ATRASADAS_HEADERS = (
    "⚠️ *Cobranças atrasadas* — {n}",
    "⚠️ *Atrasadas* — {n} cobrança(s) em aberto",
    "⚠️ *Cobranças vencidas* — {n}",
)

# Saúde da entrega das mensagens "frias" (destinatário não escreveu nas últimas 24 h).
SAUDE_MIN_AMOSTRAS = int(os.environ.get("WA_HEALTH_MIN_SAMPLES", "15"))
SAUDE_MIN_ENTREGA = float(os.environ.get("WA_HEALTH_MIN_DELIVERY_RATE", "0.7"))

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
                   where pi.tenant_id = $2
                     and cl.billing_day = $1
                     and pi.monthly_fee is not null
                     and not exists (
                         select 1 from charges c
                         where c.pool_id = pi.id
                           and date_trunc('month', c.created_at) = date_trunc('month', now())
                     )""",
                hoje.day, tenant_id,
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
                   where v.tenant_id = $1
                     and v.status = 'scheduled'
                     and pi.active and cl.active
                     and v.scheduled_date::date = current_date
                   order by v.scheduled_date""",
                tenant_id,
            )

            if not visitas:
                continue

            whatsapp_row = await conn.fetchrow(
                "select whatsapp_id from tenant_phones where tenant_id = $1 and is_primary = true limit 1",
                tenant_id,
            )
            if not whatsapp_row:
                continue

            linhas = [random.choice(_AGENDA_HEADERS).format(n=len(visitas)), ""]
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
                   where tenant_id = $1
                     and status = 'pending' and due_date is not null and due_date < current_date
                   returning id""",
                tenant_id,
            )
            total_marcadas += len(marcadas)

            atrasadas = await conn.fetch(
                """select c.amount, c.due_date, cl.name as client_name
                   from charges c
                   join clients cl on cl.id = c.client_id
                   where c.tenant_id = $1 and c.status = 'overdue'
                   order by c.due_date""",
                tenant_id,
            )

            if not atrasadas:
                continue

            whatsapp_row = await conn.fetchrow(
                "select whatsapp_id from tenant_phones where tenant_id = $1 and is_primary = true limit 1",
                tenant_id,
            )
            if not whatsapp_row:
                continue

            linhas = [random.choice(_ATRASADAS_HEADERS).format(n=len(atrasadas)), ""]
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


TESTE_LEMBRETE_DIAS = 2  # avisa quando faltam até 2 dias para o teste acabar


async def lembrar_fim_do_teste(db_pool: asyncpg.Pool):
    """Avisa uma única vez o técnico em teste que o prazo está acabando e como assinar.
    O UPDATE ... RETURNING marca o aviso como enviado e devolve só quem acabou de ser
    marcado, então dois schedulers (ou uma reexecução) não mandam duas mensagens. Se o
    envio falhar, o aviso não é repetido: o aviso de fim do teste (abaixo) ainda sai."""
    async with db_pool.acquire() as conn:
        a_avisar = await conn.fetch(
            """update tenants set trial_reminder_sent_at = now()
               where plano = 'trial' and status = 'ativo'
                 and trial_reminder_sent_at is null
                 and trial_ends_at > now()
                 and trial_ends_at <= now() + make_interval(days => $1)
               returning id, nome, trial_ends_at""",
            TESTE_LEMBRETE_DIAS,
        )
        avisados = 0
        for row in a_avisar:
            phone = await conn.fetchval(
                "select whatsapp_id from tenant_phones where tenant_id = $1 and is_primary limit 1",
                row["id"],
            )
            if not phone:
                continue
            ate = row["trial_ends_at"].astimezone().strftime("%d/%m")
            try:
                await send_whatsapp_message(
                    phone,
                    f"⏳ Seu teste do PoolFlux termina em {ate}.\n"
                    "Para continuar sem perder seus clientes, piscinas e visitas, "
                    f"assine em {ONBOARDING_URL} (use este mesmo número de WhatsApp).",
                )
                avisados += 1
            except Exception as err:  # noqa: BLE001 — falha de envio não desfaz o registro
                print(f"scheduler: falha ao lembrar fim do teste ({row['id']}): {err}", flush=True)
    print(f"scheduler: lembrar_fim_do_teste — {len(a_avisar)} marcado(s), {avisados} avisado(s)")


async def encerrar_testes_vencidos(db_pool: asyncpg.Pool):
    """Suspende tenants em acesso experimental (plano 'trial') cujo trial_ends_at
    passou e avisa o técnico. UPDATE ... RETURNING deixa a transição atômica:
    mesmo com dois schedulers, cada tenant só é suspenso (e avisado) uma vez."""
    async with db_pool.acquire() as conn:
        vencidos = await conn.fetch(
            """update tenants set status = 'suspenso'
               where plano = 'trial' and status = 'ativo'
                 and trial_ends_at is not null and trial_ends_at < now()
               returning id""",
        )
        avisados = 0
        for row in vencidos:
            phone = await conn.fetchval(
                "select whatsapp_id from tenant_phones where tenant_id = $1 and is_primary limit 1",
                row["id"],
            )
            if not phone:
                continue
            try:
                await send_whatsapp_message(
                    phone,
                    "Seu período de teste do PoolFlux terminou. 🏊\n"
                    "Seus clientes, piscinas e visitas ficam guardados. Para continuar "
                    f"usando, assine em {ONBOARDING_URL} (com este mesmo número de WhatsApp).",
                )
                avisados += 1
            except Exception as err:  # noqa: BLE001 — falha de envio não desfaz a suspensão
                print(f"scheduler: falha ao avisar fim do teste ({row['id']}): {err}", flush=True)
    print(f"scheduler: encerrar_testes_vencidos — {len(vencidos)} suspenso(s), {avisados} avisado(s)")


DIARIO_RETENCAO_DIAS = int(os.environ.get("CHANGE_LOG_RETENTION_DAYS", "90"))


async def limpar_diario_de_alteracoes(db_pool: asyncpg.Pool):
    """Apaga do diário de alterações (change_log) o que passou da retenção. O 'antes/depois' guarda a linha
    inteira (dados do técnico e dos clientes dele), então não fica para sempre. As ações vazias saem junto."""
    async with db_pool.acquire() as conn:
        # Função do dono do banco: atravessa todos os técnicos, o que o papel do agente (com RLS) não faz.
        removidas = await conn.fetchval("select purge_change_log($1)", DIARIO_RETENCAO_DIAS)
    print(f"scheduler: limpar_diario_de_alteracoes — {removidas} ação(ões) com mais de {DIARIO_RETENCAO_DIAS} dias removida(s)")


async def excluir_contas_encerradas(db_pool: asyncpg.Pool):
    """Aplica o prazo de retenção da Política de Privacidade: apaga contas canceladas (ou testes vencidos
    sem assinatura) há mais de ACCOUNT_RETENTION_DAYS. ACCOUNT_RETENTION_DRY_RUN=1 só lista, sem apagar."""
    import boto3  # import tardio: só esta rotina usa o armazenamento

    bucket = os.environ.get("S3_BUCKET", "poolfluxdata-media")
    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT_URL"],
        aws_access_key_id=os.environ["S3_ACCESS_KEY"],
        aws_secret_access_key=os.environ["S3_SECRET_KEY"],
        region_name=os.environ.get("S3_REGION", "garage"),
    )
    dry = os.environ.get("ACCOUNT_RETENTION_DRY_RUN", "") == "1"
    async with db_pool.acquire() as conn:
        expiradas = await retention.find_expired(conn)
        for row in expiradas:
            tenant_id = str(row["id"])
            if dry:
                print(f"scheduler: excluir_contas_encerradas — [simulação] apagaria {tenant_id} ({row['nome']})")
                continue
            try:
                # Mídia primeiro: se falhar, a conta continua e a próxima execução tenta de novo.
                removed = await asyncio.to_thread(retention.delete_media, s3, bucket, tenant_id)
                await retention.purge_tenant(conn, tenant_id, row["nome"], removed)
                print(f"scheduler: excluir_contas_encerradas — conta {tenant_id} apagada ({removed} arquivo(s))")
            except Exception as err:  # noqa: BLE001 — uma conta com problema não impede as outras
                print(f"scheduler: excluir_contas_encerradas — falha em {tenant_id}: {type(err).__name__}: {err}")
                await send_ops_alert(db_pool, f"retencao-{tenant_id}", f"⚠️ PoolFlux: não consegui apagar a conta {tenant_id} após o prazo: {type(err).__name__}")
    print(f"scheduler: excluir_contas_encerradas — {len(expiradas)} conta(s) elegível(is){' (simulação)' if dry else ''}")


LEADS_PARADOS_HORAS = float(os.environ.get("LEADS_ALERT_AFTER_HOURS", "4"))


async def lembrar_leads_parados(db_pool: asyncpg.Pool):
    """Interessados do formulário /teste que ninguém atendeu: quem recebe resposta no mesmo dia converte mais.
    Avisa no horário comercial (8h às 20h) quando há pedido 'novo' parado há mais de LEADS_ALERT_AFTER_HOURS."""
    from datetime import datetime

    if not 8 <= datetime.now().hour < 20:
        return
    async with db_pool.acquire() as conn:
        row = await conn.fetchrow(
            """select count(*)::int as n, extract(epoch from now() - min(created_at)) / 3600 as horas
               from leads l
               where l.status = 'novo' and l.created_at < now() - make_interval(secs => $1)
                 -- quem já virou técnico (acesso liberado sem passar pelo botão do lead) não está "parado"
                 and not exists (select 1 from tenant_phones tp where tp.whatsapp_id = l.whatsapp_id)""",
            LEADS_PARADOS_HORAS * 3600,
        )
    print(f"scheduler: lembrar_leads_parados — {row['n']} interessado(s) sem contato")
    if row["n"]:
        await send_ops_alert(
            db_pool, "leads-parados",
            f"⏰ PoolFlux: {row['n']} interessado(s) no teste sem contato há mais de {LEADS_PARADOS_HORAS:g} h "
            f"(o mais antigo, {row['horas']:.0f} h). Libere ou responda em /admin/leads.",
            cooldown_hours=4,
        )


async def verificar_saude_whatsapp(db_pool: asyncpg.Pool):
    """Alerta antecipado de bloqueio: se muitas mensagens frias das últimas 24 h não foram
    entregues (sem confirmação 'entregue' do WhatsApp), o número pode estar limitado. Ignora os
    últimos 10 min (as confirmações ainda estão chegando) e amostras pequenas demais."""
    async with db_pool.acquire() as conn:
        row = await conn.fetchrow(
            """select count(*)::int as total,
                      count(*) filter (where ack >= 2)::int as entregues,
                      count(*) filter (where ack >= 3)::int as lidas,
                      count(*) filter (where errored_at is not null)::int as erros
               from wa_outbound
               where cold and sent_at > now() - interval '24 hours'
                 and sent_at < now() - interval '10 minutes'
                 -- só conversas 1:1: grupos e Status nunca trazem confirmação de entrega e derrubariam a taxa
                 and (chat_id like '%@c.us' or chat_id like '%@lid')"""
        )
    total = row["total"]
    if total < SAUDE_MIN_AMOSTRAS:
        print(f"scheduler: verificar_saude_whatsapp — {total} mensagem(ns) fria(s), amostra pequena demais")
        return
    entrega = row["entregues"] / total
    print(f"scheduler: verificar_saude_whatsapp — {total} frias, {entrega:.0%} entregues, "
          f"{row['lidas']} lidas, {row['erros']} com erro")
    if entrega < SAUDE_MIN_ENTREGA:
        await send_ops_alert(
            db_pool, "wa_entrega_baixa",
            f"⚠️ PoolFlux: só {entrega:.0%} das {total} mensagens frias das últimas 24 h foram "
            f"entregues ({row['erros']} com erro). O número do WhatsApp pode estar limitado. "
            "Reduza os envios aos clientes finais e confira o painel admin.",
        )


async def main():
    global _redis
    _redis = Redis.from_url(os.environ["REDIS_URL"]) if os.environ.get("REDIS_URL") else None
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
    scheduler.add_job(
        limpar_diario_de_alteracoes,
        trigger=CronTrigger(hour=3, minute=40),
        args=[db_pool],
        id="limpar_diario_de_alteracoes",
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        excluir_contas_encerradas,
        trigger=CronTrigger(hour=4, minute=10),
        args=[db_pool],
        id="excluir_contas_encerradas",
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        lembrar_leads_parados,
        trigger=CronTrigger(minute=20),  # de hora em hora, só em horário comercial
        args=[db_pool],
        id="lembrar_leads_parados",
        misfire_grace_time=1800,
    )
    scheduler.add_job(
        verificar_saude_whatsapp,
        trigger=CronTrigger(minute=5),  # de hora em hora
        args=[db_pool],
        id="verificar_saude_whatsapp",
        misfire_grace_time=1800,
    )
    scheduler.add_job(
        lembrar_fim_do_teste,
        trigger=CronTrigger(hour=COBRANCAS_ATRASADAS_HORA, minute=25),
        args=[db_pool],
        id="lembrar_fim_do_teste",
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        encerrar_testes_vencidos,
        trigger=CronTrigger(hour=COBRANCAS_ATRASADAS_HORA, minute=30),
        args=[db_pool],
        id="encerrar_testes_vencidos",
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
