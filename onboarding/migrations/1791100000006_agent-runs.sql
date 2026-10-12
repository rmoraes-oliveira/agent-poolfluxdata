-- Up Migration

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

-- Down Migration

drop index if exists idx_llm_usage_problems;
alter table llm_usage
    drop column if exists duration_ms,
    drop column if exists status,
    drop column if exists tools,
    drop column if exists tool_errors,
    drop column if exists error;
