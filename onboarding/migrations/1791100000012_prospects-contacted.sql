-- Up Migration

-- Quando o prospect foi abordado (marcado no admin ao enviar o lote). Sem isso o painel só sabe quem
-- respondeu, e a taxa de resposta não tem denominador.
alter table prospects add column if not exists contacted_at timestamptz;
create index if not exists idx_prospects_next on prospects (origem, created_at, whatsapp_id) where contacted_at is null;

-- Down Migration

drop index if exists idx_prospects_next;
alter table prospects drop column if exists contacted_at;
