-- Up Migration

-- Números abordados em prospecção (Instagram etc.) que ainda não são técnicos. O webhook usa esta
-- tabela para NÃO entregar ao agente a resposta de quem recebeu uma abordagem fria: ele guarda a
-- resposta aqui para o Rodrigo tratar à mão. Se o número virar tenant (tenant_phones), o roteamento
-- normal vence e o prospect deixa de ser silenciado.
create table if not exists prospects (
    whatsapp_id   text primary key,          -- formato WAHA: 5511999998888@c.us
    nome          text,
    perfil        text,                      -- @ do Instagram, quando houver
    origem        text not null default 'instagram',
    created_at    timestamptz not null default now(),
    replied_at    timestamptz,               -- última resposta recebida
    reply_count   int not null default 0,
    last_reply    text,                      -- texto da última resposta (truncado)
    handled       boolean not null default false  -- marcado pelo Rodrigo depois de responder à mão
);
create index if not exists idx_prospects_unhandled on prospects (replied_at desc) where replied_at is not null and not handled;

-- Down Migration

drop table if exists prospects;
