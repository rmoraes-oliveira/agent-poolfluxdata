-- Up Migration

-- Permite recomeçar o aquecimento do envio de prospecção (depois de uma restrição do WhatsApp, por exemplo):
-- o "dia N de envio" passa a contar só os envios depois desta data.
alter table outreach_control add column if not exists warmup_from timestamptz;

-- Down Migration

alter table outreach_control drop column if exists warmup_from;
