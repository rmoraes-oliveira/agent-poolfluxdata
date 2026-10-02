-- Up Migration

-- PoolFluxData — baseline schema (multi-tenant)
-- Cada tenant = um técnico/empresa pagante. Isolamento via tenant_id em toda tabela de domínio.
--
-- Esta migration é a "baseline": reflete o schema real do banco já em
-- produção/dev no momento em que o controle de migrations foi
-- introduzido (ver db/schema.sql, mantido só como referência histórica
-- de leitura — não roda mais sozinho, as migrations em
-- onboarding/migrations/ são a fonte da verdade a partir de agora).

create extension if not exists "pgcrypto";

-- ─────────────────────────────────────────────────────────────
-- Tenants (técnicos/empresas que assinam o produto)
-- ─────────────────────────────────────────────────────────────
create table if not exists tenants (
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
    created_at              timestamptz not null default now(),
    activated_at            timestamptz
);

-- Mapeia o número de WhatsApp que fala com o agente para um tenant.
-- Passo crítico: WAHA usa UMA sessão central, então este é o único jeito
-- de saber "quem" está mandando a mensagem.
create table if not exists tenant_phones (
    id              uuid primary key default gen_random_uuid(),
    tenant_id       uuid not null references tenants(id) on delete cascade,
    whatsapp_id     text not null unique,   -- ex: "5511999998888@c.us" (formato WAHA)
    is_primary      boolean not null default true,
    verified_at     timestamptz,            -- setado quando o OTP é confirmado
    created_at      timestamptz not null default now()
);
create index if not exists idx_tenant_phones_tenant on tenant_phones(tenant_id);

-- Códigos OTP de verificação de WhatsApp durante o onboarding.
-- Não referencia tenant diretamente: o tenant só é criado após a
-- confirmação do código (evita lixo de tenants nunca verificados).
create table if not exists onboarding_otps (
    id              uuid primary key default gen_random_uuid(),
    whatsapp_id     text not null,
    code_hash       text not null,          -- hash do código, nunca texto puro
    nome            text not null,          -- dados do form, usados ao criar o tenant após confirmação
    attempts        int not null default 0,
    expires_at      timestamptz not null,
    confirmed_at    timestamptz,
    created_at      timestamptz not null default now()
);
create index if not exists idx_onboarding_otps_whatsapp on onboarding_otps(whatsapp_id);

-- ─────────────────────────────────────────────────────────────
-- Clients (donos das piscinas, cadastrados pelo técnico)
-- ─────────────────────────────────────────────────────────────
create table if not exists clients (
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
create index if not exists idx_clients_tenant on clients(tenant_id);

-- ─────────────────────────────────────────────────────────────
-- Pools (uma por cliente, pode ter mais de uma)
-- ─────────────────────────────────────────────────────────────
create table if not exists pools (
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
create index if not exists idx_pools_tenant on pools(tenant_id);
create index if not exists idx_pools_client on pools(client_id);

-- ─────────────────────────────────────────────────────────────
-- Products (catálogo de produtos químicos usados)
-- ─────────────────────────────────────────────────────────────
create table if not exists products (
    id              uuid primary key default gen_random_uuid(),
    tenant_id       uuid not null references tenants(id) on delete cascade,
    name            text not null,          -- cloro granulado, algicida, barrilha...
    unit            text not null,          -- kg, L, g, un
    unit_cost       numeric,
    created_at      timestamptz not null default now()
);
create index if not exists idx_products_tenant on products(tenant_id);
-- Usado por register_visit para criar o produto automaticamente na
-- primeira vez que o técnico menciona (upsert por nome, case-insensitive
-- via lower()) sem duplicar "Cloro Granulado" e "cloro granulado".
create unique index if not exists idx_products_tenant_name on products(tenant_id, lower(name));

-- ─────────────────────────────────────────────────────────────
-- Visits: tanto agendamento futuro quanto registro de manutenção
-- realizada. Uma visita nasce (a) já concluída, quando o técnico apenas
-- relata um serviço feito na hora, ou (b) agendada, quando marca uma
-- visita futura (com ou sem recorrência) — nesse caso os campos de
-- execução (checklist, produtos, fotos) ficam nulos até a conclusão.
-- ─────────────────────────────────────────────────────────────
create table if not exists visits (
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
create index if not exists idx_visits_tenant on visits(tenant_id);
create index if not exists idx_visits_pool on visits(pool_id);
create index if not exists idx_visits_scheduled_date on visits(scheduled_date);
create index if not exists idx_visits_visit_date on visits(visit_date);
create index if not exists idx_visits_recurrence_origin on visits(recurrence_origin_id);

-- Produtos aplicados em cada visita (para análise de consumo)
create table if not exists visit_products (
    id              uuid primary key default gen_random_uuid(),
    tenant_id       uuid not null references tenants(id) on delete cascade,
    visit_id        uuid not null references visits(id) on delete cascade,
    product_id      uuid not null references products(id),
    quantity        numeric not null
);
create index if not exists idx_visit_products_tenant on visit_products(tenant_id);
create index if not exists idx_visit_products_visit on visit_products(visit_id);
create index if not exists idx_visit_products_product on visit_products(product_id);

-- ─────────────────────────────────────────────────────────────
-- Charges
-- ─────────────────────────────────────────────────────────────
create table if not exists charges (
    id              uuid primary key default gen_random_uuid(),
    tenant_id       uuid not null references tenants(id) on delete cascade,
    client_id       uuid not null references clients(id) on delete cascade,
    pool_id         uuid references pools(id),
    visit_id        uuid references visits(id),
    amount          numeric not null,
    status          text not null default 'pending',  -- pending, paid, overdue, cancelled
    due_date        date,
    paid_at         timestamptz,
    -- Checkout Session criada na conta Connect do técnico (não na conta
    -- da plataforma) — ver worker/tools/billing.py::charge_client.
    stripe_checkout_session_id text,
    payment_link                text,
    created_at      timestamptz not null default now()
);
create index if not exists idx_charges_tenant on charges(tenant_id);
create index if not exists idx_charges_client on charges(client_id);
create index if not exists idx_charges_pool on charges(pool_id);
create index if not exists idx_charges_status on charges(status);

-- ─────────────────────────────────────────────────────────────
-- Histórico de conversa (contexto do agente por tenant)
-- Memória de curto prazo fica no Redis; isto é o histórico persistido.
-- ─────────────────────────────────────────────────────────────
create table if not exists messages (
    id              uuid primary key default gen_random_uuid(),
    tenant_id       uuid not null references tenants(id) on delete cascade,
    whatsapp_id     text not null,          -- remetente (chat)
    direction       text not null,          -- 'in' ou 'out'
    content         text not null,
    metadata        jsonb,
    created_at      timestamptz not null default now()
);
create index if not exists idx_messages_tenant on messages(tenant_id);
create index if not exists idx_messages_created on messages(created_at);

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

do $$
begin
    if not exists (select 1 from pg_policies where policyname = 'tenant_isolation_clients') then
        create policy tenant_isolation_clients on clients
            using (tenant_id = current_setting('app.tenant_id', true)::uuid);
    end if;
    if not exists (select 1 from pg_policies where policyname = 'tenant_isolation_pools') then
        create policy tenant_isolation_pools on pools
            using (tenant_id = current_setting('app.tenant_id', true)::uuid);
    end if;
    if not exists (select 1 from pg_policies where policyname = 'tenant_isolation_products') then
        create policy tenant_isolation_products on products
            using (tenant_id = current_setting('app.tenant_id', true)::uuid);
    end if;
    if not exists (select 1 from pg_policies where policyname = 'tenant_isolation_visits') then
        create policy tenant_isolation_visits on visits
            using (tenant_id = current_setting('app.tenant_id', true)::uuid);
    end if;
    if not exists (select 1 from pg_policies where policyname = 'tenant_isolation_visit_products') then
        create policy tenant_isolation_visit_products on visit_products
            using (tenant_id = current_setting('app.tenant_id', true)::uuid);
    end if;
    if not exists (select 1 from pg_policies where policyname = 'tenant_isolation_charges') then
        create policy tenant_isolation_charges on charges
            using (tenant_id = current_setting('app.tenant_id', true)::uuid);
    end if;
    if not exists (select 1 from pg_policies where policyname = 'tenant_isolation_messages') then
        create policy tenant_isolation_messages on messages
            using (tenant_id = current_setting('app.tenant_id', true)::uuid);
    end if;
end $$;

-- Down Migration

drop table if exists messages;
drop table if exists charges;
drop table if exists visit_products;
drop table if exists visits;
drop table if exists products;
drop table if exists pools;
drop table if exists clients;
drop table if exists onboarding_otps;
drop table if exists tenant_phones;
drop table if exists tenants;
