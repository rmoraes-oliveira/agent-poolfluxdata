-- Up Migration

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

-- Down Migration

drop table if exists leads;
