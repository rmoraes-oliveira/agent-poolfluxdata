-- Up Migration

-- Move billing_day de pools para clients: um cliente com várias piscinas
-- deve ter um único ciclo de cobrança consolidado, não um por piscina
-- (charge_client não tinha como calcular o vencimento automaticamente
-- quando o técnico não informava devido a essa ambiguidade). Idempotente
-- (checa se a coluna já existe em cada lado) porque esta mudança já foi
-- aplicada manualmente no banco de dev antes do controle de migrations
-- existir — rodar de novo não deve falhar nem duplicar dado.

do $$
begin
    if not exists (
        select 1 from information_schema.columns
        where table_name = 'clients' and column_name = 'billing_day'
    ) then
        alter table clients add column billing_day int check (billing_day between 1 and 28);

        update clients cl
        set billing_day = sub.min_day
        from (
            select pi.client_id, min(pi.billing_day) as min_day
            from pools pi
            where pi.billing_day is not null
            group by pi.client_id
        ) sub
        where cl.id = sub.client_id;
    end if;

    if exists (
        select 1 from information_schema.columns
        where table_name = 'pools' and column_name = 'billing_day'
    ) then
        alter table pools drop column billing_day;
    end if;
end $$;

-- Down Migration

do $$
begin
    if not exists (
        select 1 from information_schema.columns
        where table_name = 'pools' and column_name = 'billing_day'
    ) then
        alter table pools add column billing_day int check (billing_day between 1 and 28);

        update pools pi
        set billing_day = cl.billing_day
        from clients cl
        where cl.id = pi.client_id and cl.billing_day is not null;
    end if;

    if exists (
        select 1 from information_schema.columns
        where table_name = 'clients' and column_name = 'billing_day'
    ) then
        alter table clients drop column billing_day;
    end if;
end $$;
