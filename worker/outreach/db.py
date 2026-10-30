"""Acesso ao banco do envio de prospecção. Toda a regra "nunca enviar para quem não pode" fica aqui, em SQL:
o candidato só sai da fila se estiver em prospects E na fila, não for técnico, não tiver pedido para sair,
respondido, sido tratado nem contatado."""

import json
import unicodedata

import asyncpg

CONTROL_JSON = ("filters", "last_state")


def norm_city(text: str | None) -> str | None:
    if not text:
        return None
    t = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in t if not unicodedata.combining(c)).strip() or None


async def get_control(conn) -> dict:
    await conn.execute("insert into outreach_control (id) values (1) on conflict do nothing")
    row = dict(await conn.fetchrow("select * from outreach_control where id = 1"))
    for key in CONTROL_JSON:
        if isinstance(row.get(key), str):
            row[key] = json.loads(row[key])
    return row


async def set_control(conn, **fields) -> None:
    sets, args = [], []
    for key, value in fields.items():
        args.append(json.dumps(value) if key in CONTROL_JSON else value)
        sets.append(f"{key} = ${len(args)}" + ("::jsonb" if key in CONTROL_JSON else ""))
    await conn.execute(f"update outreach_control set {', '.join(sets)}, updated_at = now() where id = 1", *args)


async def sync_status(conn) -> None:
    """Reflete na fila o que aconteceu em prospects (pedido para sair, resposta) e em tenant_phones."""
    await conn.execute(
        """update outreach_queue q set status = 'nao_abordar'
           from prospects p where p.whatsapp_id = q.whatsapp_id and p.opted_out_at is not null
             and q.status in ('pendente', 'enviado')"""
    )
    await conn.execute(
        """update outreach_queue q set status = 'nao_abordar'
           where q.status in ('pendente', 'enviado')
             and exists (select 1 from tenant_phones tp where tp.whatsapp_id = q.whatsapp_id)"""
    )
    await conn.execute(
        """update outreach_queue q set status = 'respondeu'
           from prospects p where p.whatsapp_id = q.whatsapp_id and (p.replied_at is not null or p.handled)
             and q.status in ('pendente', 'enviado')"""
    )


async def recover_stuck(conn) -> int:
    """Envio que ficou 'enviando' (processo caiu no meio): resultado incerto, NÃO reenvia."""
    n1 = await conn.execute(
        """update outreach_queue set status = 'erro', last_error = 'envio_interrompido'
           where status = 'enviando' and claimed_at < now() - interval '10 minutes'"""
    )
    n2 = await conn.execute(
        """update outreach_queue set status = 'enviado', followup_id = 'interrompido', followup_at = now()
           where status = 'followup_enviando' and claimed_at < now() - interval '10 minutes'"""
    )
    return int(n1.split()[-1]) + int(n2.split()[-1])


async def blocking_reasons(conn, whatsapp_id: str, kind: str) -> list[str]:
    """Motivos para NÃO enviar a este número agora (lista vazia = pode). Reconferido logo antes de cada envio."""
    row = await conn.fetchrow(
        """select (select count(*) from prospects where whatsapp_id = $1) > 0 as in_prospects,
                  (select count(*) from outreach_queue where whatsapp_id = $1) > 0 as in_queue,
                  (select count(*) from tenant_phones where whatsapp_id = $1) > 0 as is_tenant,
                  coalesce((select opted_out_at is not null from prospects where whatsapp_id = $1), false) as opted_out,
                  coalesce((select replied_at is not null from prospects where whatsapp_id = $1), false) as replied,
                  coalesce((select handled from prospects where whatsapp_id = $1), false) as handled,
                  coalesce((select contacted_at is not null from prospects where whatsapp_id = $1), false) as contacted,
                  coalesce((select followup_at is not null from outreach_queue where whatsapp_id = $1), false) as followed""",
        whatsapp_id,
    )
    reasons = []
    if not row["in_prospects"]:
        reasons.append("fora_de_prospects")
    if not row["in_queue"]:
        reasons.append("fora_da_fila")
    if row["is_tenant"]:
        reasons.append("ja_e_tecnico")
    if row["opted_out"]:
        reasons.append("pediu_para_sair")
    if row["replied"]:
        reasons.append("ja_respondeu")
    if row["handled"]:
        reasons.append("ja_tratado")
    if kind == "primeiro" and row["contacted"]:
        reasons.append("ja_contatado")
    if kind == "followup" and row["followed"]:
        reasons.append("followup_ja_enviado")
    return reasons


_ELIGIBLE = """
    p.opted_out_at is null and p.replied_at is null and not p.handled
    and not exists (select 1 from tenant_phones tp where tp.whatsapp_id = q.whatsapp_id)
    and ($1::text[] is null or q.queue = any($1))
    and ($2::text is null or q.cidade_norm = $2)
    and ($3::text is null or q.uf = $3)
    and ($4::text is null or p.origem = $4)"""


def _filter_args(filters: dict) -> list:
    queues = filters.get("queue")
    return [
        [queues] if isinstance(queues, str) else queues,
        norm_city(filters.get("cidade")),
        (filters.get("uf") or None) and filters["uf"].upper(),
        filters.get("origem") or None,
    ]


async def peek_first_contacts(conn, filters: dict, limit: int) -> list[dict]:
    rows = await conn.fetch(
        f"""select q.whatsapp_id, p.nome, q.cidade, q.uf, q.queue, p.origem
            from outreach_queue q join prospects p using (whatsapp_id)
            where q.status = 'pendente' and p.contacted_at is null and {_ELIGIBLE}
            order by q.created_at, q.whatsapp_id limit $5""",
        *_filter_args(filters), limit,
    )
    return [dict(r) for r in rows]


async def claim_first_contact(conn, filters: dict) -> dict | None:
    row = await conn.fetchrow(
        f"""with c as (
              select q.whatsapp_id from outreach_queue q join prospects p using (whatsapp_id)
              where q.status = 'pendente' and p.contacted_at is null and {_ELIGIBLE}
              order by q.created_at, q.whatsapp_id limit 1 for update of q skip locked)
            update outreach_queue q set status = 'enviando', attempts = q.attempts + 1, claimed_at = now()
            from c where q.whatsapp_id = c.whatsapp_id
            returning q.whatsapp_id, (select nome from prospects where whatsapp_id = q.whatsapp_id) as nome""",
        *_filter_args(filters),
    )
    return {**dict(row), "kind": "primeiro"} if row else None


async def due_followups(conn, filters: dict, min_days: int) -> list[dict]:
    rows = await conn.fetch(
        f"""select q.whatsapp_id, p.nome, q.contacted_at
            from outreach_queue q join prospects p using (whatsapp_id)
            where q.status = 'enviado' and q.followup_at is null
              and q.contacted_at <= now() - make_interval(days => $5) and {_ELIGIBLE}
            order by q.contacted_at limit 50""",
        *_filter_args(filters), min_days,
    )
    return [dict(r) for r in rows]


async def claim_followup(conn, whatsapp_id: str) -> dict | None:
    row = await conn.fetchrow(
        """update outreach_queue q set status = 'followup_enviando', attempts = q.attempts + 1, claimed_at = now()
           where q.whatsapp_id = $1 and q.status = 'enviado' and q.followup_at is null
           returning q.whatsapp_id, (select nome from prospects where whatsapp_id = q.whatsapp_id) as nome""",
        whatsapp_id,
    )
    return {**dict(row), "kind": "followup"} if row else None


async def log(conn, whatsapp_id: str, kind: str, result: str, *, msg_id=None, variation_id=None, error=None) -> None:
    await conn.execute(
        """insert into outreach_log (whatsapp_id, kind, result, msg_id, variation_id, error)
           values ($1, $2, $3, $4, $5, $6)""",
        whatsapp_id, kind, result, msg_id, variation_id, (error or None) and error[:300],
    )


async def mark_sent(conn, whatsapp_id: str, kind: str, variation_id: str, msg_id: str | None) -> None:
    async with conn.transaction():
        if kind == "primeiro":
            await conn.execute(
                """update outreach_queue set status = 'enviado', variation_id = $2, contacted_at = now(), last_error = null
                   where whatsapp_id = $1""",
                whatsapp_id, variation_id,
            )
            await conn.execute(
                "update prospects set contacted_at = coalesce(contacted_at, now()) where whatsapp_id = $1", whatsapp_id
            )
        else:
            await conn.execute(
                "update outreach_queue set status = 'enviado', followup_id = $2, followup_at = now() where whatsapp_id = $1",
                whatsapp_id, variation_id,
            )
        await log(conn, whatsapp_id, kind, "sent", msg_id=msg_id, variation_id=variation_id)


async def mark_failure(conn, whatsapp_id: str, kind: str, result: str, error: str) -> None:
    """Falha NÃO reenvia sozinha: o primeiro contato vai para 'erro' e o follow-up fica marcado como tentado."""
    async with conn.transaction():
        if kind == "primeiro":
            await conn.execute(
                "update outreach_queue set status = 'erro', last_error = $2 where whatsapp_id = $1", whatsapp_id, error[:300]
            )
        else:
            await conn.execute(
                """update outreach_queue set status = 'enviado', followup_id = 'erro', followup_at = now(), last_error = $2
                   where whatsapp_id = $1""",
                whatsapp_id, error[:300],
            )
        await log(conn, whatsapp_id, kind, result, error=error)


async def mark_blocked(conn, whatsapp_id: str, kind: str, reasons: list[str]) -> None:
    async with conn.transaction():
        if kind == "primeiro":
            hard = {"fora_de_prospects", "fora_da_fila", "ja_e_tecnico", "pediu_para_sair"}
            status = "nao_abordar" if hard & set(reasons) else "respondeu" if {"ja_respondeu", "ja_tratado"} & set(reasons) else "enviado"
            await conn.execute("update outreach_queue set status = $2 where whatsapp_id = $1", whatsapp_id, status)
        else:
            await conn.execute(
                "update outreach_queue set status = 'enviado', followup_id = 'bloqueado', followup_at = now() where whatsapp_id = $1",
                whatsapp_id,
            )
        await log(conn, whatsapp_id, kind, "bloqueado", error=",".join(reasons))


async def sent_today(conn, tz: str) -> int:
    return await conn.fetchval(
        """select count(*) from outreach_log
           where result = 'sent' and (sent_at at time zone $1)::date = (now() at time zone $1)::date""",
        tz,
    )


async def sending_day_number(conn, tz: str, since=None) -> int:
    """1 no primeiro dia com envio real, 2 no segundo dia com envio... (conta dias distintos com envio).
    `since` (control.warmup_from) recomeça a contagem: só os envios depois dele contam como dias anteriores."""
    before = await conn.fetchval(
        """select count(distinct (sent_at at time zone $1)::date) from outreach_log
           where result = 'sent' and (sent_at at time zone $1)::date < (now() at time zone $1)::date
             and ($2::timestamptz is null or sent_at >= $2)""",
        tz, since,
    )
    return before + 1


async def recent_for_guard(conn, since, limit: int = 60) -> list[dict]:
    rows = await conn.fetch(
        """select l.result,
                  case when l.result <> 'sent' or l.sent_at > now() - interval '10 minutes' then null
                       else coalesce(w.ack, 0) >= 2 end as acked,
                  coalesce(p.opted_out_at is not null, false) as optout,
                  extract(epoch from now() - l.sent_at) / 3600 as age_hours
           from outreach_log l
           -- casa a confirmação pelo ID da mensagem; se a resposta do envio não trouxe o ID, pelo número e
           -- pelo horário (o webhook grava o envio em wa_outbound na hora)
           left join lateral (
               select ack from wa_outbound w
               where (l.msg_id is not null and w.msg_id = l.msg_id)
                  or (l.msg_id is null and w.chat_id = l.whatsapp_id
                      and w.sent_at between l.sent_at - interval '2 minutes' and l.sent_at + interval '2 minutes')
               order by w.sent_at limit 1) w on true
           left join prospects p on p.whatsapp_id = l.whatsapp_id
           where l.sent_at >= $1 and l.result in ('sent', 'erro', 'sem_whatsapp')
           order by l.sent_at desc, l.id desc limit $2""",
        since, limit,
    )
    return [dict(r) for r in rows]


async def pending_future_work(conn) -> int:
    """Ainda há o que fazer (pendentes ou follow-ups a vencer)? Se não, o run termina sozinho."""
    return await conn.fetchval(
        "select count(*) from outreach_queue where status = 'pendente' or (status = 'enviado' and followup_at is null)"
    )


async def stats(conn, tz: str) -> dict:
    by_status = {r["status"]: r["n"] for r in await conn.fetch("select status, count(*)::int as n from outreach_queue group by 1")}
    today = await conn.fetchrow(
        """select count(*) filter (where result = 'sent')::int as enviados,
                  count(*) filter (where result = 'erro')::int as erros,
                  count(*) filter (where result = 'sem_whatsapp')::int as sem_whatsapp,
                  count(*) filter (where result = 'bloqueado')::int as bloqueados
           from outreach_log where (sent_at at time zone $1)::date = (now() at time zone $1)::date""",
        tz,
    )
    replies = await conn.fetchval(
        """select count(*)::int from outreach_queue q join prospects p using (whatsapp_id)
           where q.contacted_at is not null and p.replied_at is not null"""
    )
    optouts = await conn.fetchval(
        "select count(*)::int from outreach_queue q join prospects p using (whatsapp_id) where q.contacted_at is not null and p.opted_out_at is not null"
    )
    contacted = await conn.fetchval("select count(*)::int from outreach_queue where contacted_at is not null")
    return {"by_status": by_status, "today": dict(today), "replies": replies, "optouts": optouts, "contacted": contacted}
