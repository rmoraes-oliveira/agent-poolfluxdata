-- Up Migration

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

-- Down Migration

drop function if exists wrote_recently(text);
drop function if exists purge_change_log(int);
alter default privileges in schema public revoke select, insert, update, delete on tables from poolflux_app;
alter default privileges in schema public revoke usage, select on sequences from poolflux_app;
revoke all on all tables in schema public from poolflux_app;
revoke all on all sequences in schema public from poolflux_app;
revoke usage on schema public from poolflux_app;
drop role if exists poolflux_app;
