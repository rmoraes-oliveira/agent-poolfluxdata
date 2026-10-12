-- Up Migration

-- Painel admin: acesso experimental (trial) e consumo de IA por tenant.
--
-- Trial: tenants.plano = 'trial' + status 'ativo' + trial_ends_at. O scheduler
-- suspende o tenant quando trial_ends_at passa. admin_note guarda quem é e por
-- que ganhou o acesso.
--
-- llm_usage: uma linha por execução do agente (kind 'llm', com tokens e custo) e
-- por comando respondido sem LLM (kind 'command', tokens zero) — este último
-- mede quanto o roteador de comandos evita. cost_usd é calculado na hora de
-- gravar (worker/usage.py), então mudar o preço do modelo depois não reescreve
-- o histórico. Sem RLS: é dado da plataforma, lido só pelo painel admin.

alter table tenants
    add column if not exists trial_ends_at timestamptz,
    add column if not exists admin_note    text;

create table if not exists llm_usage (
    id                  bigserial primary key,
    tenant_id           uuid not null references tenants(id) on delete cascade,
    kind                text not null default 'llm',      -- 'llm' | 'command'
    model               text,
    tool_group          text,
    input_tokens        int not null default 0,
    output_tokens       int not null default 0,
    cache_read_tokens   int not null default 0,
    cost_usd            numeric(12, 6) not null default 0,
    created_at          timestamptz not null default now()
);
create index if not exists idx_llm_usage_tenant_created on llm_usage(tenant_id, created_at desc);
create index if not exists idx_llm_usage_created on llm_usage(created_at);

-- Down Migration

drop table if exists llm_usage;
alter table tenants
    drop column if exists trial_ends_at,
    drop column if exists admin_note;
