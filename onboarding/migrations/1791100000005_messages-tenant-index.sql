-- Up Migration

-- Painel admin: a lista de técnicos ordena por "última mensagem recebida" de cada tenant, e a aba
-- de conversas pagina as mensagens do tenant do mais novo para o mais antigo. Este índice atende
-- as duas consultas sem varrer a tabela inteira quando houver muitas mensagens.

create index if not exists idx_messages_tenant_dir_created
    on messages (tenant_id, direction, created_at desc);

-- Down Migration

drop index if exists idx_messages_tenant_dir_created;
