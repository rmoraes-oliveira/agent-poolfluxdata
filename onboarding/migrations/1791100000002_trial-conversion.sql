-- Up Migration

-- Conversão de teste em assinatura. Um técnico em teste (plano 'trial') que paga pelo
-- /assinar continua sendo o MESMO tenant (clientes, piscinas e histórico ficam), e o
-- webhook do Stripe troca o plano. trial_converted_at marca quando isso aconteceu (métrica
-- de conversão no painel admin). trial_reminder_sent_at evita repetir o lembrete de fim de
-- teste; o painel zera o campo ao estender o teste.

alter table tenants
    add column if not exists trial_converted_at     timestamptz,
    add column if not exists trial_reminder_sent_at timestamptz;

-- Down Migration

alter table tenants
    drop column if exists trial_converted_at,
    drop column if exists trial_reminder_sent_at;
