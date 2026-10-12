-- Up Migration

-- Como a cobrança foi paga: 'stripe' (webhook do link de pagamento) ou, quando o
-- técnico dá baixa à mão pelo agente (tool mark_charge_paid): pix, dinheiro,
-- transferencia, cartao, outro. Idempotente: em bancos que já ganharam a coluna
-- por ALTER manual, não faz nada.

alter table charges add column if not exists payment_method text;

-- Down Migration

alter table charges drop column if exists payment_method;
