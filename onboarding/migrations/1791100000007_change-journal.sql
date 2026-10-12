-- Up Migration

-- Diário de alterações do agente + base do "desfazer". O worker marca cada chamada de ferramenta de escrita
-- com um agent_actions.id (set_config('app.action_id', ..., true)); os gatilhos abaixo gravam, para cada
-- linha de clients/pools/visits/visit_products/products/charges alterada DENTRO dessa ação, o antes e o
-- depois em change_log. Mudanças feitas fora de uma ação (scheduler, onboarding, painel) não entram: o
-- gatilho só registra quando app.action_id está definido.
--
-- Os "antes/depois" guardam a linha inteira (inclui nome, telefone, endereço do cliente): é o dado do
-- próprio técnico, na mesma base, com a mesma isolação por tenant. change_log é purgado após 90 dias.
-- Efeitos externos (WhatsApp enviado ao cliente, link do Stripe criado/desativado) não são desfeitos:
-- ficam anotados em agent_actions.side_effects para o agente avisar o técnico.

create table if not exists agent_actions (
    id            uuid primary key,
    -- Ordem de verdade das ações: dentro de uma transação now() é sempre o mesmo, então duas ações da
    -- mesma mensagem empatariam e "a última" ficaria ambígua.
    seq           bigserial not null,
    tenant_id     uuid not null references tenants(id) on delete cascade,
    tool          text not null,
    side_effects  text,
    undoable      boolean not null default true,   -- false: criou algo fora do banco que não dá para desfazer (ex.: link de pagamento no Stripe)
    created_at    timestamptz not null default clock_timestamp(),
    undone_at     timestamptz
);
create index if not exists idx_agent_actions_tenant_seq on agent_actions (tenant_id, seq desc);

create table if not exists change_log (
    id          bigserial primary key,
    action_id   uuid not null references agent_actions(id) on delete cascade,
    tenant_id   uuid not null,
    table_name  text not null,
    op          text not null,            -- INSERT | UPDATE | DELETE
    row_id      uuid not null,
    before      jsonb,
    after       jsonb,
    created_at  timestamptz not null default now()
);
create index if not exists idx_change_log_action on change_log (action_id, id);
create index if not exists idx_change_log_created on change_log (created_at);

alter table agent_actions enable row level security;
alter table change_log enable row level security;
create policy tenant_isolation_agent_actions on agent_actions
    using (tenant_id = current_setting('app.tenant_id', true)::uuid);
create policy tenant_isolation_change_log on change_log
    using (tenant_id = current_setting('app.tenant_id', true)::uuid);

create or replace function journal_change() returns trigger language plpgsql as $$
declare
    v_action uuid := nullif(current_setting('app.action_id', true), '')::uuid;
    v_old    jsonb;
    v_new    jsonb;
begin
    if v_action is null then
        return coalesce(new, old);
    end if;
    v_old := case when tg_op <> 'INSERT' then to_jsonb(old) end;
    v_new := case when tg_op <> 'DELETE' then to_jsonb(new) end;
    if tg_op = 'UPDATE' and v_old = v_new then
        return new;  -- UPDATE que não mudou nada: sem ruído
    end if;
    insert into change_log (action_id, tenant_id, table_name, op, row_id, before, after)
    values (v_action,
            (coalesce(v_new, v_old) ->> 'tenant_id')::uuid,
            tg_table_name, tg_op,
            (coalesce(v_new, v_old) ->> 'id')::uuid,
            v_old, v_new);
    return coalesce(new, old);
end $$;

create trigger trg_journal_clients        after insert or update or delete on clients        for each row execute function journal_change();
create trigger trg_journal_pools          after insert or update or delete on pools          for each row execute function journal_change();
create trigger trg_journal_visits         after insert or update or delete on visits         for each row execute function journal_change();
create trigger trg_journal_visit_products after insert or update or delete on visit_products for each row execute function journal_change();
create trigger trg_journal_products       after insert or update or delete on products       for each row execute function journal_change();
create trigger trg_journal_charges        after insert or update or delete on charges        for each row execute function journal_change();

-- Down Migration

drop trigger if exists trg_journal_charges on charges;
drop trigger if exists trg_journal_products on products;
drop trigger if exists trg_journal_visit_products on visit_products;
drop trigger if exists trg_journal_visits on visits;
drop trigger if exists trg_journal_pools on pools;
drop trigger if exists trg_journal_clients on clients;
drop function if exists journal_change();
drop table if exists change_log;
drop table if exists agent_actions;
