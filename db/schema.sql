-- PoolFluxData — schema (multi-tenant) — REFERÊNCIA HISTÓRICA, NÃO EXECUTA MAIS
--
-- Este arquivo NÃO roda mais automaticamente (removido do
-- docker-entrypoint-initdb.d no docker-compose.yml). O controle de
-- schema a partir de agora é via migrations versionadas em
-- onboarding/migrations/ (node-pg-migrate) — rode `npm run migrate up`
-- dentro do container onboarding (ou localmente com DATABASE_URL
-- apontando pro Postgres) para aplicar. Qualquer mudança de schema daqui
-- pra frente deve virar uma migration nova (`npm run migrate create
-- nome-da-mudanca -j sql`), nunca uma edição direta deste arquivo.
--
-- Mantido só como leitura rápida do schema atual, sem precisar somar
-- mentalmente todas as migrations — mas pode ficar desatualizado se
-- alguém esquecer de espelhar uma migration aqui, então em caso de
-- dúvida a fonte da verdade é onboarding/migrations/.
--
-- Cada tenant = um técnico/empresa pagante. Isolamento via tenant_id em toda tabela de domínio.

create extension if not exists "pgcrypto";

-- ─────────────────────────────────────────────────────────────
-- Tenants (técnicos/empresas que assinam o produto)
-- ─────────────────────────────────────────────────────────────
create table tenants (
    id                      uuid primary key default gen_random_uuid(),
    nome                    text not null,
    plano                   text not null default 'basico',
    -- pending_verification: aguardando confirmação do OTP do WhatsApp
    -- pending_payment: OTP confirmado, aguardando checkout do Stripe
    -- ativo: pagamento confirmado, agente liberado
    -- suspenso / cancelado: assinatura encerrada ou inadimplente
    status                  text not null default 'pending_verification',
    stripe_customer_id      text unique,
    stripe_subscription_id text unique,
    -- Stripe Connect (Express): sub-conta do técnico usada para cobrar o
    -- cliente final dele. Diferente de stripe_customer_id/subscription_id
    -- acima, que são da ASSINATURA do técnico com a PoolFluxData — dois
    -- fluxos de dinheiro totalmente separados.
    stripe_connect_account_id  text unique,
    -- true quando a conta Connect está apta a receber pagamentos
    -- (charges_enabled=true no evento account.updated). Antes disso, o
    -- técnico ainda não pode gerar cobrança para o cliente final.
    stripe_connect_ready       boolean not null default false,
    -- Acesso experimental (plano 'trial'): suspenso pelo scheduler após trial_ends_at.
    trial_ends_at              timestamptz,
    admin_note                 text,
    trial_converted_at         timestamptz,   -- quando o teste virou assinatura paga
    trial_reminder_sent_at     timestamptz,   -- lembrete de fim de teste já enviado
    notify_clients             boolean not null default false,  -- assistente pode mandar mensagem aos clientes finais
    created_at              timestamptz not null default now(),
    activated_at            timestamptz
);

-- Mapeia o número de WhatsApp que fala com o agente para um tenant.
-- Passo crítico: WAHA usa UMA sessão central, então este é o único jeito
-- de saber "quem" está mandando a mensagem.
create table tenant_phones (
    id              uuid primary key default gen_random_uuid(),
    tenant_id       uuid not null references tenants(id) on delete cascade,
    whatsapp_id     text not null unique,   -- ex: "5511999998888@c.us" (formato WAHA)
    is_primary      boolean not null default true,
    verified_at     timestamptz,            -- setado quando o OTP é confirmado
    created_at      timestamptz not null default now()
);
create index idx_tenant_phones_tenant on tenant_phones(tenant_id);

-- Códigos OTP de verificação de WhatsApp durante o onboarding.
-- Não referencia tenant diretamente: o tenant só é criado após a
-- confirmação do código (evita lixo de tenants nunca verificados).
create table onboarding_otps (
    id              uuid primary key default gen_random_uuid(),
    whatsapp_id     text not null,
    code_hash       text not null,          -- hash do código, nunca texto puro
    nome            text not null,          -- dados do form, usados ao criar o tenant após confirmação
    attempts        int not null default 0,
    expires_at      timestamptz not null,
    confirmed_at    timestamptz,
    created_at      timestamptz not null default now()
);
create index idx_onboarding_otps_whatsapp on onboarding_otps(whatsapp_id);

-- ─────────────────────────────────────────────────────────────
-- Clients (donos das piscinas, cadastrados pelo técnico)
-- ─────────────────────────────────────────────────────────────
create table clients (
    id              uuid primary key default gen_random_uuid(),
    tenant_id       uuid not null references tenants(id) on delete cascade,
    name            text not null,
    phone           text,
    address         text,
    notes           text,
    -- Dia de cobrança do cliente (não por piscina): um cliente com
    -- várias piscinas tem um único ciclo de cobrança consolidado, não
    -- um por piscina. monthly_fee continua em pools (cada piscina pode
    -- ter mensalidade diferente), só billing_day subiu pro cliente.
    billing_day     int check (billing_day between 1 and 28),  -- 28 evita problema em fevereiro
    -- Inativar em vez de apagar — client tem visits/charges
    -- referenciando (on delete cascade), então um delete de verdade
    -- perderia histórico financeiro/operacional junto.
    active          boolean not null default true,
    created_at      timestamptz not null default now()
);
create index idx_clients_tenant on clients(tenant_id);

-- ─────────────────────────────────────────────────────────────
-- Pools (uma por cliente, pode ter mais de uma)
-- ─────────────────────────────────────────────────────────────
create table pools (
    id                  uuid primary key default gen_random_uuid(),
    tenant_id           uuid not null references tenants(id) on delete cascade,
    client_id           uuid not null references clients(id) on delete cascade,
    nickname            text,               -- ex: "Piscina principal", "Piscina infantil"
    volume_liters       numeric,
    treatment_type      text,               -- cloro, sal, ozônio...
    equipment           jsonb,              -- {"bomba": "...", "filtro": "...", "aquecedor": bool}
    -- Cobrança recorrente da mensalidade (cliente final paga o técnico).
    -- Precisa estar preenchida, mais o billing_day do CLIENTE (não desta
    -- tabela — ver clients.billing_day), para o job de geração automática
    -- de cobrança (ver Etapa "faturas recorrentes") considerar a piscina.
    monthly_fee         numeric,
    notes               text,
    -- Mesma lógica de clients.active — inativar preserva histórico de
    -- visits/charges em vez de apagar.
    active              boolean not null default true,
    created_at          timestamptz not null default now()
);
create index idx_pools_tenant on pools(tenant_id);
create index idx_pools_client on pools(client_id);

-- ─────────────────────────────────────────────────────────────
-- Products (catálogo de produtos químicos usados)
-- ─────────────────────────────────────────────────────────────
create table products (
    id              uuid primary key default gen_random_uuid(),
    tenant_id       uuid not null references tenants(id) on delete cascade,
    name            text not null,          -- cloro granulado, algicida, barrilha...
    unit            text not null,          -- kg, L, g, un
    unit_cost       numeric,
    created_at      timestamptz not null default now()
);
create index idx_products_tenant on products(tenant_id);
-- Usado por register_visit para criar o produto automaticamente na
-- primeira vez que o técnico menciona (upsert por nome, case-insensitive
-- via lower()) sem duplicar "Cloro Granulado" e "cloro granulado".
create unique index idx_products_tenant_name on products(tenant_id, lower(name));

-- ─────────────────────────────────────────────────────────────
-- Visits: tanto agendamento futuro quanto registro de manutenção
-- realizada. Uma visita nasce (a) já concluída, quando o técnico apenas
-- relata um serviço feito na hora, ou (b) agendada, quando marca uma
-- visita futura (com ou sem recorrência) — nesse caso os campos de
-- execução (checklist, produtos, fotos) ficam nulos até a conclusão.
-- ─────────────────────────────────────────────────────────────
create table visits (
    id                  uuid primary key default gen_random_uuid(),
    tenant_id           uuid not null references tenants(id) on delete cascade,
    pool_id             uuid not null references pools(id) on delete cascade,
    status              text not null default 'completed'
                        check (status in ('scheduled', 'completed', 'cancelled')),
    scheduled_date      timestamptz,    -- quando a visita deve/deveria acontecer
    visit_date          timestamptz,    -- quando de fato foi concluída (null se ainda agendada)
    checklist           jsonb,          -- {"ph": 7.2, "cloro_livre": 1.5, "limpeza_filtro": true, ...}
    notes               text,
    photo_urls          text[],
    -- Recorrência: presente apenas na visita "raiz" que originou a série
    -- (recurrence_origin_id nulo). As ocorrências geradas a partir dela
    -- apontam de volta pra raiz, mas não repetem o tipo — evita ter que
    -- atualizar N linhas se o técnico decidir mudar a frequência.
    recurrence_type     text check (recurrence_type in ('weekly', 'biweekly', 'monthly')),
    recurrence_origin_id uuid references visits(id),
    created_at          timestamptz not null default now()
);
create index idx_visits_tenant on visits(tenant_id);
create index idx_visits_pool on visits(pool_id);
create index idx_visits_scheduled_date on visits(scheduled_date);
create index idx_visits_visit_date on visits(visit_date);
create index idx_visits_recurrence_origin on visits(recurrence_origin_id);

-- Produtos aplicados em cada visita (para análise de consumo)
create table visit_products (
    id              uuid primary key default gen_random_uuid(),
    tenant_id       uuid not null references tenants(id) on delete cascade,
    visit_id        uuid not null references visits(id) on delete cascade,
    product_id      uuid not null references products(id),
    quantity        numeric not null
);
create index idx_visit_products_tenant on visit_products(tenant_id);
create index idx_visit_products_visit on visit_products(visit_id);
create index idx_visit_products_product on visit_products(product_id);

-- ─────────────────────────────────────────────────────────────
-- Charges
-- ─────────────────────────────────────────────────────────────
create table charges (
    id              uuid primary key default gen_random_uuid(),
    tenant_id       uuid not null references tenants(id) on delete cascade,
    client_id       uuid not null references clients(id) on delete cascade,
    pool_id         uuid references pools(id),
    visit_id        uuid references visits(id),
    amount          numeric not null,
    status          text not null default 'pending',  -- pending, paid, overdue, cancelled
    due_date        date,
    paid_at         timestamptz,
    -- Como foi pago: 'stripe' (link, via webhook) ou, quando o técnico baixa à
    -- mão pelo agente (mark_charge_paid): pix, dinheiro, transferencia, cartao, outro.
    payment_method  text,
    -- Checkout Session criada na conta Connect do técnico (não na conta
    -- da plataforma) — ver worker/agent.py::cobrar_cliente.
    stripe_checkout_session_id text,
    payment_link                text,
    created_at      timestamptz not null default now()
);
create index idx_charges_tenant on charges(tenant_id);
create index idx_charges_client on charges(client_id);
create index idx_charges_pool on charges(pool_id);
create index idx_charges_status on charges(status);

-- ─────────────────────────────────────────────────────────────
-- Histórico de conversa (contexto do agente por tenant)
-- Memória de curto prazo fica no Redis; isto é o histórico persistido.
-- ─────────────────────────────────────────────────────────────
create table messages (
    id              uuid primary key default gen_random_uuid(),
    tenant_id       uuid not null references tenants(id) on delete cascade,
    whatsapp_id     text not null,          -- remetente (chat)
    direction       text not null,          -- 'in' ou 'out'
    content         text not null,
    metadata        jsonb,
    created_at      timestamptz not null default now()
);
create index idx_messages_tenant on messages(tenant_id);
create index idx_messages_created on messages(created_at);

-- ─────────────────────────────────────────────────────────────
-- Row Level Security (isolamento multi-tenant em nível de banco)
-- A aplicação deve fazer: SET app.tenant_id = '<uuid>'; antes de cada query.
-- ─────────────────────────────────────────────────────────────
alter table clients enable row level security;
alter table pools enable row level security;
alter table products enable row level security;
alter table visits enable row level security;
alter table visit_products enable row level security;
alter table charges enable row level security;
alter table messages enable row level security;

create policy tenant_isolation_clients on clients
    using (tenant_id = current_setting('app.tenant_id', true)::uuid);
create policy tenant_isolation_pools on pools
    using (tenant_id = current_setting('app.tenant_id', true)::uuid);
create policy tenant_isolation_products on products
    using (tenant_id = current_setting('app.tenant_id', true)::uuid);
create policy tenant_isolation_visits on visits
    using (tenant_id = current_setting('app.tenant_id', true)::uuid);
create policy tenant_isolation_visit_products on visit_products
    using (tenant_id = current_setting('app.tenant_id', true)::uuid);
create policy tenant_isolation_charges on charges
    using (tenant_id = current_setting('app.tenant_id', true)::uuid);
create policy tenant_isolation_messages on messages
    using (tenant_id = current_setting('app.tenant_id', true)::uuid);

-- ─────────────────────────────────────────────────────────────
-- Consumo de IA por tenant (painel admin). Sem RLS: dado da plataforma.
-- kind: 'llm' (execução do agente) | 'command' (respondido sem LLM, tokens zero)
-- ─────────────────────────────────────────────────────────────
create table llm_usage (
    id                  bigserial primary key,
    tenant_id           uuid not null references tenants(id) on delete cascade,
    kind                text not null default 'llm',
    model               text,
    tool_group          text,
    input_tokens        int not null default 0,
    output_tokens       int not null default 0,
    cache_read_tokens   int not null default 0,
    cost_usd            numeric(12, 6) not null default 0,
    created_at          timestamptz not null default now(),
    -- por execução do agente: duração, status ('ok'|'tool_error'|'failed'), ferramentas chamadas
    -- (só os nomes, sem argumentos) e erro curto. Falhas: kind = 'failure'.
    duration_ms         int,
    status              text not null default 'ok',
    tools               text[],
    tool_errors         int not null default 0,
    error               text
);
create index idx_llm_usage_tenant_created on llm_usage(tenant_id, created_at desc);
create index idx_llm_usage_created on llm_usage(created_at);
create index idx_llm_usage_problems on llm_usage (created_at) where status <> 'ok';

-- ─────────────────────────────────────────────────────────────
-- Envios do assistente e confirmações de entrega (saúde do número de WhatsApp).
-- cold = destinatário não escreveu nas últimas 24 h. Sem RLS: dado da plataforma.
-- ─────────────────────────────────────────────────────────────
create table wa_outbound (
    msg_id        text primary key,
    chat_id       text not null,
    cold          boolean not null default false,
    sent_at       timestamptz not null default now(),
    ack           int not null default 0,
    delivered_at  timestamptz,
    read_at       timestamptz,
    errored_at    timestamptz
);
create index idx_wa_outbound_sent on wa_outbound(sent_at desc);

create table ops_alerts (
    key           text primary key,
    last_sent_at  timestamptz not null default now()
);

-- ─────────────────────────────────────────────────────────────
-- Diário de alterações do agente (desfazer). Ver a migration 1791100000007.
-- ─────────────────────────────────────────────────────────────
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

-- leads (migration 1791100000008)
-- Interessados em testar o PoolFlux (formulário público /teste). Ainda não são tenants:
-- o admin avalia e libera o acesso de teste (createTrial), que marca o lead como convertido.
-- O consentimento (versão do texto, data, IP) fica registrado, como nos aceites de assinatura.
create table if not exists leads (
    id               uuid primary key default gen_random_uuid(),
    nome             text not null,
    whatsapp_id      text not null,
    cidade           text,
    n_clientes       text,                  -- faixa informada: '1-10', '11-30', '31-60', '60+'
    origem           text,                  -- utm_source / ref da URL
    status           text not null default 'novo'
                     check (status in ('novo', 'contatado', 'convertido', 'descartado')),
    tenant_id        uuid references tenants(id) on delete set null,
    consent_version  text not null,
    consent_at       timestamptz not null default now(),
    ip               text,
    user_agent       text,
    created_at       timestamptz not null default now()
);
create unique index if not exists idx_leads_whatsapp on leads(whatsapp_id);
create index if not exists idx_leads_status_created on leads(status, created_at desc);
create index if not exists idx_leads_ip_created on leads(ip, created_at desc);

-- tenants.cancelled_at (migration 1791100000009)
-- Quando a conta foi cancelada: é daqui que conta o prazo de exclusão dos dados (Política de
-- Privacidade, seção 7). Um gatilho preenche, em vez de cada ponto do código que cancela:
-- vale para o webhook do Stripe, para o admin e para qualquer UPDATE futuro. Reativar zera.
alter table tenants add column if not exists cancelled_at timestamptz;

create or replace function set_tenant_cancelled_at() returns trigger language plpgsql as $$
begin
    if new.status = 'cancelado' and old.status is distinct from 'cancelado' then
        new.cancelled_at := now();
    elsif new.status <> 'cancelado' then
        new.cancelled_at := null;
    end if;
    return new;
end $$;

drop trigger if exists trg_tenant_cancelled_at on tenants;
create trigger trg_tenant_cancelled_at before update of status on tenants
    for each row execute function set_tenant_cancelled_at();

-- Quem já estava cancelado começa a contar a partir de hoje (não há data anterior confiável).
update tenants set cancelled_at = now() where status = 'cancelado' and cancelled_at is null;

-- migration 1791100000000 (charges-payment-method)
-- Como a cobrança foi paga: 'stripe' (webhook do link de pagamento) ou, quando o
-- técnico dá baixa à mão pelo agente (tool mark_charge_paid): pix, dinheiro,
-- transferencia, cartao, outro. Idempotente: em bancos que já ganharam a coluna
-- por ALTER manual, não faz nada.

alter table charges add column if not exists payment_method text;

-- migration 1791100000001 (admin-trial-usage)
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

-- migration 1791100000002 (trial-conversion)
-- Conversão de teste em assinatura. Um técnico em teste (plano 'trial') que paga pelo
-- /assinar continua sendo o MESMO tenant (clientes, piscinas e histórico ficam), e o
-- webhook do Stripe troca o plano. trial_converted_at marca quando isso aconteceu (métrica
-- de conversão no painel admin). trial_reminder_sent_at evita repetir o lembrete de fim de
-- teste; o painel zera o campo ao estender o teste.

alter table tenants
    add column if not exists trial_converted_at     timestamptz,
    add column if not exists trial_reminder_sent_at timestamptz;

-- migration 1791100000003 (admin-audit)
-- Registro de auditoria do painel admin: quem (origem) consultou os dados de qual técnico,
-- e as ações que mudam estado (criar/estender teste, suspender, login). O painel mostra
-- dados pessoais dos clientes dos técnicos (nomes, telefones, endereços, conversas), então
-- cada acesso a esses dados fica registrado. tenant_nome guarda o nome na hora, para o
-- registro continuar legível se o tenant for apagado (tenant_id vira null).

create table if not exists admin_audit (
    id           bigserial primary key,
    action       text not null,            -- ex: 'ver_conversas', 'login_ok', 'criar_teste'
    tenant_id    uuid references tenants(id) on delete set null,
    tenant_nome  text,
    detail       text,
    origin       text,
    created_at   timestamptz not null default now()
);
create index if not exists idx_admin_audit_created on admin_audit(created_at desc);
create index if not exists idx_admin_audit_tenant on admin_audit(tenant_id, created_at desc);

-- migration 1791100000004 (whatsapp-safety)
-- Proteção do número de WhatsApp do assistente (um número só atende todos os técnicos):
--
-- tenants.notify_clients: o assistente só manda mensagem para os CLIENTES FINAIS do técnico
-- (resumo de visita, link de cobrança) se o técnico ligou isso. Padrão desligado: quem nunca
-- pediu para receber e marca como spam é o sinal que mais leva ao bloqueio do número.
--
-- wa_outbound: cada mensagem enviada pelo assistente, casada com as confirmações de entrega do
-- WAHA (message.ack). "cold" = o destinatário não escreveu para o número nas últimas 24 h
-- (cliente final, ou técnico que ficou um dia sem falar). A taxa de entrega e leitura dessas
-- mensagens frias é o alerta antecipado de bloqueio. msg_id é só o ID final da mensagem: o
-- evento de envio e o de confirmação trazem o resto do identificador (número x lid) diferente.
--
-- ops_alerts: controle de repetição dos alertas operacionais (um por chave a cada N horas).

alter table tenants add column if not exists notify_clients boolean not null default false;

create table if not exists wa_outbound (
    msg_id        text primary key,
    chat_id       text not null,
    cold          boolean not null default false,
    sent_at       timestamptz not null default now(),
    ack           int not null default 0,   -- 0 pendente, 1 servidor, 2 entregue, 3 lida, 4 reproduzida
    delivered_at  timestamptz,
    read_at       timestamptz,
    errored_at    timestamptz
);
create index if not exists idx_wa_outbound_sent on wa_outbound(sent_at desc);

create table if not exists ops_alerts (
    key           text primary key,
    last_sent_at  timestamptz not null default now()
);

-- migration 1791100000005 (messages-tenant-index)
-- Painel admin: a lista de técnicos ordena por "última mensagem recebida" de cada tenant, e a aba
-- de conversas pagina as mensagens do tenant do mais novo para o mais antigo. Este índice atende
-- as duas consultas sem varrer a tabela inteira quando houver muitas mensagens.

create index if not exists idx_messages_tenant_dir_created
    on messages (tenant_id, direction, created_at desc);

-- migration 1791100000006 (agent-runs)
-- Registro de cada execução do agente (alimenta o painel admin): quais ferramentas foram chamadas,
-- quanto demorou e se algo deu errado. Os ARGUMENTOS das ferramentas não são gravados (têm nomes,
-- telefones e endereços); só os nomes e uma mensagem de erro curta.
--
-- status: 'ok' | 'tool_error' (alguma ferramenta devolveu erro) | 'failed' (a mensagem não foi
-- processada: exceção, e foi para a DLQ). Falhas entram como kind = 'failure', separadas das
-- execuções normais (kind = 'llm') para não inflar a contagem de uso de IA.

alter table llm_usage
    add column if not exists duration_ms int,
    add column if not exists status      text not null default 'ok',
    add column if not exists tools       text[],
    add column if not exists tool_errors int not null default 0,
    add column if not exists error       text;

create index if not exists idx_llm_usage_problems on llm_usage (created_at) where status <> 'ok';

-- migration 1791100000010 (app-role)
-- O worker, o scheduler e o webhook falavam com o banco como "poolflux": superusuário e dono das
-- tabelas, para quem o Postgres ignora as políticas de RLS. Na prática o isolamento entre técnicos
-- não existia: consultas sem filtro de tenant (agenda, pendências, lista de clientes) devolviam os
-- dados de todos. Este papel não é superusuário nem dono, então o RLS passa a valer de verdade.
-- O onboarding/admin segue com o papel dono, porque o painel consulta todos os técnicos.
do $$
begin
    if not exists (select 1 from pg_roles where rolname = 'poolflux_app') then
        create role poolflux_app nologin nosuperuser nobypassrls nocreatedb nocreaterole;
    end if;
end $$;

grant usage on schema public to poolflux_app;
grant select, insert, update, delete on all tables in schema public to poolflux_app;
grant usage, select on all sequences in schema public to poolflux_app;
alter default privileges in schema public grant select, insert, update, delete on tables to poolflux_app;
alter default privileges in schema public grant usage, select on sequences to poolflux_app;

-- Tabelas do cadastro e do controle de migrações não são do agente.
revoke all on onboarding_otps from poolflux_app;
do $$ begin
    if to_regclass('public.pgmigrations') is not null then
        revoke all on pgmigrations from poolflux_app;
    end if;
end $$;

-- A limpeza do diário de alterações atravessa todos os técnicos, o que o RLS (corretamente) não deixa o
-- papel do agente fazer. Em vez de dar bypass ao papel inteiro, só esta função roda com os direitos do dono.
create or replace function purge_change_log(days int) returns bigint
language sql security definer set search_path = public as $$
    with del as (delete from agent_actions where created_at < now() - make_interval(days => days) returning 1)
    select count(*) from del
$$;
revoke all on function purge_change_log(int) from public;
grant execute on function purge_change_log(int) to poolflux_app;

-- O webhook precisa saber se um número escreveu nas últimas 24 h, antes de saber de qual técnico é a
-- mensagem. Também atravessa os técnicos, então também é uma função estreita do dono.
create or replace function wrote_recently(chat text) returns boolean
language sql security definer set search_path = public as $$
    select exists (select 1 from messages
                   where whatsapp_id = chat and direction = 'in' and created_at > now() - interval '24 hours')
$$;
revoke all on function wrote_recently(text) from public;
grant execute on function wrote_recently(text) to poolflux_app;
