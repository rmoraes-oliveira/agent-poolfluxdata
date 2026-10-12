-- Up Migration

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

-- Down Migration

drop table if exists admin_audit;
