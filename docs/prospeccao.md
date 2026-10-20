# Prospecção por WhatsApp (serviço `outreach`)

Envia o primeiro contato (e um follow-up) aos prospects, pelo **mesmo número e sessão do WAHA** do assistente.
Depois de `run --send` roda sozinho, dentro da janela de horário, até acabar a fila ou você parar.

## Regras que o serviço nunca quebra
- Só envia a quem está em `prospects` **e** na fila (`outreach_queue`). Reconferido logo antes de cada envio.
- Nunca envia a técnico (`tenant_phones`), a quem pediu para sair, respondeu, foi tratado ou já foi contatado.
- Nunca envia duas vezes ao mesmo número. Envio com erro ou resultado incerto **não é refeito sozinho**.
- Aquecimento obrigatório: dia 1 = 10 mensagens, dia 2 = 20, dia 3 = 40, depois o teto `OUTREACH_DAILY_MAX` (150).
  Só se desliga com `--sem-aquecimento-eu-aceito-o-risco`.
- Janela: segunda a sexta, 9h às 18h (America/Sao_Paulo), sem feriados nacionais, Carnaval, Sexta-feira Santa e
  Corpus Christi. Feriados locais: `OUTREACH_EXTRA_HOLIDAYS=2026-12-08,...`.
- Cadência: lotes de 10, a cada 25–30 min, com 20–90 s entre mensagens. Antes de cada envio checa se o número existe no
  WhatsApp e simula digitação.
- Mensagens dos técnicos têm prioridade: se o ritmo do worker está ocupado, a prospecção espera.

## Passo a passo
```bash
COMPOSE="docker compose --env-file .env.prod -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.tunnel.yml"

# 1. aplicar a migration das tabelas (uma vez) e subir o serviço
$COMPOSE up -d --build onboarding        # a imagem do onboarding leva a migration nova
$COMPOSE exec onboarding npx node-pg-migrate -j sql up
$COMPOSE up -d --build outreach

# 2. importar a fila (cadastra em prospects ANTES de qualquer envio; cidade/UF vêm de leads_cnpj.csv e
#    leads_googlemaps.csv, se estiverem na mesma pasta do arquivo)
scripts/outreach.py import-prospects prospects_import_alta.csv

# 3. conferir as mensagens (nada é enviado nem gravado)
scripts/outreach.py preview --limit 20
scripts/outreach.py preview --limit 20 --cidade campinas --uf SP

# 4. simular um lote
scripts/outreach.py run

# 5. iniciar o envio real (pede para digitar ENVIAR). Comece pequeno: --limit 3
scripts/outreach.py run --send --limit 3
scripts/outreach.py run --send
scripts/outreach.py run --send --uf SP --limit 200     # filtros: --cidade --uf --origem --queue; --limit = total do run

# 6. acompanhar e parar
scripts/outreach.py status
scripts/outreach.py stop
```
O acompanhamento também está na aba **Prospecção** do admin (funil, respostas, saídas).

## Mensagens
Montadas de `marketing/whatsapp-mensagens.json` (blocos combináveis, sem repetir a combinação nem a abertura do envio
anterior). Usa o primeiro nome só quando o contato é uma pessoa **e** o primeiro nome está na lista de nomes comuns de
`worker/outreach/messages.py`; caso contrário usa a abertura sem nome (a maioria da lista "alta" é empresa).
Follow-up: um só, 4 dias úteis depois, F1–F3 em rodízio, só para quem não respondeu nem pediu para sair.

## Kill switch (pausa sozinho)
Pausa e avisa (log e Slack, se configurado) quando, depois do último `run --send`:
- 3 erros de envio seguidos;
- entrega abaixo de 60% nas últimas 30 mensagens já confirmáveis (mínimo de 10);
- 5 pedidos para sair em 24 h, ou 25% dos destinatários (mínimo de 12).

Retomar **só com** `run --send` de novo (confira o motivo antes: `status`). Limiares em `worker/outreach/config.py`.

## Respostas e descadastro
O webhook já registra a resposta em `prospects` (`replied_at`, `last_reply`) e marca `opted_out_at` quando a mensagem é um
pedido curto e inequívoco de saída ("sair", "parar", "não quero"...). O envio só lê esse estado: quem respondeu ou saiu
nunca recebe follow-up. Trate as respostas na aba Prospecção do admin.

## O que os testes não validam
O envio real, o `check-exists` e o "digitando" no WAHA com NOWEB, e as taxas reais de entrega só se confirmam no primeiro
envio. Os testes (`worker/tests/test_outreach.py`) usam um WAHA falso.
