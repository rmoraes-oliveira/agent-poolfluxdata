-- Up Migration

-- Envio de primeiro contato por WhatsApp (serviço `outreach`, worker/outreach/). Estado idempotente:
-- um número nunca recebe duas vezes o mesmo tipo de mensagem. A tabela `prospects` continua sendo a
-- trava que impede o agente de responder ao prospect; aqui fica a fila e o controle do envio.

create table if not exists outreach_queue (
    whatsapp_id  text primary key references prospects(whatsapp_id) on delete cascade,
    queue        text not null,                       -- ex.: 'alta'
    cidade       text,
    cidade_norm  text,                                -- minúsculo e sem acento, para o filtro --cidade
    uf           text,
    status       text not null default 'pendente'
                 check (status in ('pendente', 'enviando', 'enviado', 'erro', 'nao_abordar', 'respondeu', 'followup_enviando')),
    variation_id text,                                -- combinação de blocos usada no primeiro contato
    followup_id  text,                                -- F1..F3 (ou 'erro'/'interrompido' se não saiu)
    contacted_at timestamptz,
    followup_at  timestamptz,
    attempts     int not null default 0,
    last_error   text,
    claimed_at   timestamptz,
    created_at   timestamptz not null default now()
);
create index if not exists idx_outreach_queue_next on outreach_queue (queue, created_at, whatsapp_id) where status = 'pendente';
create index if not exists idx_outreach_queue_followup on outreach_queue (contacted_at) where status = 'enviado' and followup_at is null;

create table if not exists outreach_log (
    id           bigserial primary key,
    whatsapp_id  text not null,
    kind         text not null check (kind in ('primeiro', 'followup')),
    result       text not null check (result in ('sent', 'erro', 'sem_whatsapp', 'bloqueado')),
    msg_id       text,                                -- ID final da mensagem (casa com wa_outbound.msg_id)
    variation_id text,
    error        text,
    sent_at      timestamptz not null default now()
);
create index if not exists idx_outreach_log_sent on outreach_log (sent_at desc);

-- Uma linha só (id = 1): liga/desliga, filtros do run, motivo da pausa do kill switch.
create table if not exists outreach_control (
    id              int primary key default 1 check (id = 1),
    running         boolean not null default false,
    send_enabled    boolean not null default false,   -- false = só simula
    no_warmup       boolean not null default false,
    filters         jsonb not null default '{}',
    remaining_limit int,
    paused_reason   text,
    paused_at       timestamptz,
    guard_since     timestamptz not null default now(), -- o kill switch só olha envios depois daqui
    next_batch_at   timestamptz,
    last_state      jsonb not null default '{}',      -- última combinação/abertura/follow-up (não repetir)
    updated_at      timestamptz not null default now()
);
insert into outreach_control (id) values (1) on conflict do nothing;

-- Down Migration

drop table if exists outreach_control;
drop table if exists outreach_log;
drop table if exists outreach_queue;
