-- Up Migration

-- Proteção do número de WhatsApp do assistente (um número só atende todos os técnicos):
--
-- tenants.notify_clients: o assistente só manda mensagem para os CLIENTES FINAIS do técnico
-- (resumo de visita, link de cobrança) se o técnico ligou isso. Padrão desligado: quem nunca
-- pediu para receber e marca como spam é o sinal que mais leva ao bloqueio do número.
--
-- wa_outbound: cada mensagem enviada pelo assistente, casada com as confirmações de entrega do
-- WAHA (message.ack). "cold" = o destinatário não escreveu para o número nas últimas 24 h
-- (cliente final, ou técnico que ficou um dia sem falar). A taxa de entrega e leitura dessas
-- mensagens frias é o alerta antecipado de bloqueio. msg_id é só o ID final da mensagem: o
-- evento de envio e o de confirmação trazem o resto do identificador (número x lid) diferente.
--
-- ops_alerts: controle de repetição dos alertas operacionais (um por chave a cada N horas).

alter table tenants add column if not exists notify_clients boolean not null default false;

create table if not exists wa_outbound (
    msg_id        text primary key,
    chat_id       text not null,
    cold          boolean not null default false,
    sent_at       timestamptz not null default now(),
    ack           int not null default 0,   -- 0 pendente, 1 servidor, 2 entregue, 3 lida, 4 reproduzida
    delivered_at  timestamptz,
    read_at       timestamptz,
    errored_at    timestamptz
);
create index if not exists idx_wa_outbound_sent on wa_outbound(sent_at desc);

create table if not exists ops_alerts (
    key           text primary key,
    last_sent_at  timestamptz not null default now()
);

-- Down Migration

drop table if exists ops_alerts;
drop table if exists wa_outbound;
alter table tenants drop column if exists notify_clients;
