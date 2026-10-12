-- Up Migration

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

-- Down Migration

drop trigger if exists trg_tenant_cancelled_at on tenants;
drop function if exists set_tenant_cancelled_at();
alter table tenants drop column if exists cancelled_at;
