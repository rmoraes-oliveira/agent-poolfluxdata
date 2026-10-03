-- Up Migration

-- Registro do aceite dos Termos de Uso e da Política de Privacidade.
-- No momento do aceite (envio do código por WhatsApp) o tenant ainda não
-- existe, então o aceite fica em onboarding_otps e é copiado para
-- terms_acceptances quando o código é confirmado e o tenant é criado.
-- Sem RLS: é acessada só pelo app de onboarding, que não define
-- app.tenant_id (mesmo caso de tenants/tenant_phones).

alter table onboarding_otps
    add column if not exists terms_version      text,
    add column if not exists terms_accepted_at  timestamptz,
    add column if not exists accept_ip          text,
    add column if not exists accept_user_agent  text;

create table if not exists terms_acceptances (
    id              uuid primary key default gen_random_uuid(),
    tenant_id       uuid not null references tenants(id) on delete cascade,
    whatsapp_id     text not null,
    terms_version   text not null,      -- versão de /termos e /privacidade aceita (lib/legal.ts)
    accepted_at     timestamptz not null,
    ip              text,
    user_agent      text,
    created_at      timestamptz not null default now()
);
create index if not exists idx_terms_acceptances_tenant on terms_acceptances(tenant_id);

-- Down Migration

drop table if exists terms_acceptances;
alter table onboarding_otps
    drop column if exists terms_version,
    drop column if exists terms_accepted_at,
    drop column if exists accept_ip,
    drop column if exists accept_user_agent;
