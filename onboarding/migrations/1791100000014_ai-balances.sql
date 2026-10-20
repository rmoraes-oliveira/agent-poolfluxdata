-- Up Migration

-- Saldo informado à mão (OpenAI e Groq não têm API de saldo). Cada linha é uma "calibragem": o saldo que
-- o painel do provedor mostrava em as_of. O saldo estimado = última calibragem − gasto registrado em
-- llm_usage depois dela. Recarregou ou o número divergiu? Informe o saldo de novo.
create table if not exists ai_balances (
    id          bigserial primary key,
    provider    text not null check (provider in ('openai', 'groq')),
    balance_usd numeric(12, 4) not null check (balance_usd >= 0),
    as_of       timestamptz not null default now()
);
create index if not exists idx_ai_balances_provider on ai_balances (provider, as_of desc);

-- Down Migration

drop table if exists ai_balances;
