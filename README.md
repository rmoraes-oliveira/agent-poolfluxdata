# PoolFluxData — Agente WhatsApp para técnicos de piscina

SaaS multi-tenant: cada técnico é um tenant isolado. Um único número de
WhatsApp (WAHA, sessão única) atende todos os técnicos; o roteamento por
tenant acontece a partir do número de origem da mensagem (tabela
`tenant_phones`).

## Arquitetura

```
WhatsApp → WAHA → webhook (FastAPI) → RabbitMQ → worker (agente Agno + OpenAI) → Postgres
                                                        │
                                                        └──► WAHA (resposta)

Onboarding (Next.js):
  /assinar (form) → OTP via WAHA → confirma código → cria tenant (pending_payment)
      → Stripe Checkout → [pagamento] → webhook Stripe → ativa tenant → WAHA (boas-vindas)
```

- **webhook/**: recebe eventos do WAHA, resolve `tenant_id` pelo telefone e
  publica na exchange `waha.messages` (RabbitMQ). Não tem lógica de negócio.
- **worker/**: consome a fila, garante ordenação por tenant via lock no
  Redis, chama o agente (framework **Agno**, modelo `gpt-4.1-mini` via
  OpenAI) e responde via API do WAHA. Bloqueia o atendimento normal se o
  tenant não estiver com status `ativo`.
- **onboarding/** (Next.js): página `/assinar` com formulário → confirmação
  de OTP via WhatsApp → redirecionamento ao Stripe Checkout. O webhook do
  Stripe (`/api/stripe/webhook`) ativa o tenant e dispara a mensagem de
  boas-vindas com instruções de uso.
- **db/schema.sql**: schema multi-tenant com Row Level Security (isolamento
  por `tenant_id`, setado via `SET app.tenant_id` em cada conexão).
- **worker/media.py**: baixa fotos enviadas pelo técnico via WAHA e sobe
  para um storage S3-compatible (Garage em dev — ver "Storage S3" abaixo).
- **worker/waha_client.py**: funções de envio (texto/imagem/arquivo) via
  API do WAHA — usadas pelo worker, pelo scheduler e indiretamente pelas
  tools do agente (injetadas via `RunContext.dependencies`).
- **worker/billing.py**: lógica de criação de cobrança + geração de link
  de pagamento (Stripe Connect), compartilhada entre a tool
  `cobrar_cliente` e o `scheduler.py` — módulo isolado do Agno de
  propósito (ver seção "Cobrança mensal recorrente automática").
- **worker/scheduler.py**: processo separado (mesma imagem do worker) que
  roda a geração automática de cobrança mensal recorrente 1x/dia.

### Fluxo de onboarding em detalhe

1. Técnico acessa `/assinar`, informa nome e WhatsApp.
2. `POST /api/otp/send` gera um código de 6 dígitos (hash salvo, nunca texto
   puro), envia via WAHA e valida que o número ainda não está em uso.
3. Técnico digita o código recebido. `POST /api/otp/verify` confere o hash,
   e só então **cria o tenant** (status `pending_payment`) e o
   `tenant_phones` (já com `verified_at`). Não existe tenant "fantasma" para
   quem nunca confirma o OTP.
4. Frontend chama `POST /api/stripe/checkout`, que cria uma Checkout
   Session (modo `subscription`) com `tenant_id` em metadata, e redireciona
   o técnico para o Stripe.
5. Após pagamento, o Stripe dispara `checkout.session.completed` para
   `/api/stripe/webhook`. O handler:
   - valida a assinatura do evento (`STRIPE_WEBHOOK_SECRET`);
   - ativa o tenant (`status = 'ativo'`, grava `stripe_customer_id` /
     `stripe_subscription_id`) de forma idempotente — um `UPDATE ... WHERE
     status = 'pending_payment'` que só afeta uma linha na primeira vez;
   - envia a mensagem de boas-vindas via WAHA com exemplos de uso.
6. Enquanto o tenant não está `ativo`, o **worker** intercepta qualquer
   mensagem desse número e responde com o status do cadastro (aguardando
   confirmação de OTP, aguardando pagamento, suspenso, cancelado) em vez de
   encaminhar para o agente/LLM.

### Ciclo de vida da assinatura (pós-ativação)

O webhook também trata os eventos que podem acontecer depois da ativação:

- **`invoice.payment_failed`** — uma cobrança recorrente falhou (cartão
  expirado, saldo insuficiente etc). O tenant é resolvido por
  `stripe_subscription_id`/`stripe_customer_id` (gravados na ativação),
  movido para `status = 'suspenso'`, e recebe um aviso no WhatsApp. O
  worker já bloqueia o atendimento normal para esse status.
- **`customer.subscription.deleted`** — a assinatura foi cancelada de fato
  (pelo técnico, ou pelo Stripe após esgotar as tentativas de cobrança).
  Tenant vai para `status = 'cancelado'` e recebe mensagem com o link para
  assinar novamente.
- Ambos os handlers são idempotentes (`UPDATE ... WHERE status != $novo_status`)
  e só reenviam a mensagem de WhatsApp se o status realmente mudou — evento
  duplicado do Stripe (comum, pois ele reenvia se não recebe 200 a tempo)
  não dispara mensagem repetida.

**Importante**: esses eventos só chegam se estiverem marcados na
configuração do webhook no Stripe (dashboard → Developers → Webhooks, ou
`stripe listen` local, que encaminha todos por padrão). Ao criar o webhook
endpoint em produção, selecione pelo menos:
`checkout.session.completed`, `invoice.payment_failed`,
`customer.subscription.deleted`.

### Cadastro de cliente/piscina e agenda com recorrência

Tools em `worker/agent.py`:

- **`cadastrar_cliente`** / **`cadastrar_piscina`**: cadastro conversacional
  completo — o técnico não precisa de nenhuma tela, só descreve o cliente
  e a piscina em linguagem natural. `cadastrar_piscina` aceita
  `valor_mensal`/`dia_cobranca` opcionais (campos novos em `piscinas`,
  1-28 para evitar o problema de meses sem dia 29-31) — sem os dois
  preenchidos, a piscina fica de fora da geração automática de cobrança
  mensal (ainda não implementada, ver pendências).
- **`agendar_visita`**: agenda uma visita futura (`data_agendada`,
  formato ISO), com `recorrencia_tipo` opcional (`semanal`, `quinzenal`,
  `mensal`). Quando há recorrência, gera de uma vez um lote de ocorrências
  futuras (12 para semanal/quinzenal, 6 para mensal — mesma ideia do
  `EnsureMonthlyInvoicesJob` de um produto similar: preencher a agenda de
  uma vez em vez de rodar um job periódico). Cada ocorrência é calculada a
  partir da **data raiz** (`_ocorrencia_n`), não incrementando a partir da
  anterior — importa para "mensal": incrementar a partir da anterior faria
  uma série iniciada em 31/jan cair em 28/fev e ficar presa em dia 28 para
  sempre (28/mar, 28/abr...), porque `relativedelta` nunca "recupera" o
  dia original uma vez ajustado; calculando sempre a partir da raiz, cada
  mês tenta voltar ao dia 31 quando esse mês permite (confirmado em teste
  manual contra Postgres real).
- **`listar_agenda`**: lista visitas com `status = 'agendada'` nos
  próximos N dias (padrão 7) — cliente, endereço, piscina, data.
- **`registrar_visita`** ganhou o parâmetro opcional
  `visita_agendada_id`: quando informado, **atualiza** a visita agendada
  para `status = 'concluida'` em vez de criar uma linha nova — preserva o
  vínculo com a série de recorrência (`recorrencia_origem_id`). Sem esse
  parâmetro, continua criando uma visita solta (relato espontâneo, sem
  agendamento prévio).

O modelo de `visitas` mudou de "só registro do que já aconteceu" para
suportar as duas coisas: `status` (`agendada`/`concluida`/`cancelada`),
`data_agendada` separado de `data_visita` (só preenchido na conclusão).

### Anexos de visita (foto, documento, vídeo) e notificação do cliente final

1. O técnico manda um ou mais anexos na conversa (com ou sem legenda),
   **antes** do comando de registrar a visita — foto, documento (ex: nota
   fiscal em PDF) ou vídeo curto (ex: problema no equipamento) são todos
   tratados da mesma forma. O `worker` detecta `hasMedia: true` no evento
   do WAHA, baixa o arquivo em streaming (autenticado com `WAHA_API_KEY`,
   rejeitando com `AttachmentTooLargeError` acima de
   `MAX_ATTACHMENT_SIZE_BYTES` = 20MB) e sobe para o bucket S3-compatible,
   **privado** (`worker/media.py::download_and_store_media`). Cada
   entrada do buffer no Redis (`pending_media:<tenant>:<whatsapp_id>`,
   TTL de 30 min) é um JSON `{"key": ..., "mimetype": ...}` — a key é o
   que persiste; o mimetype só importa na hora de reenviar ao cliente
   (decide entre `sendImage`, com preview inline, ou `sendFile` para
   documento/vídeo). O técnico recebe uma confirmação curta por tipo
   ("📸 Foto recebida!", "📄 Documento recebido!", "🎥 Vídeo recebido!").
2. Quando o técnico manda o comando de registrar a visita (linguagem
   natural, ex: "registrar visita na piscina do João, pH 7.2, troquei o
   filtro"), a tool `registrar_visita` (`worker/agent.py`) consome esse
   buffer, grava as *keys* em `visitas.fotos_urls` (o nome da coluna é
   legado — hoje guarda anexos de qualquer tipo, não só fotos) e limpa o
   buffer.
3. Na sequência, a mesma tool busca o `cliente_id` da piscina e, **se o
   cliente tiver telefone cadastrado**, monta um resumo da visita
   (checklist formatado + produtos aplicados + observações) e envia por
   WhatsApp ao cliente. Para cada anexo, gera uma **URL pré-assinada**
   (`media.py::presign`, válida por 15 min) e a envia pelo canal certo
   para o tipo. O técnico não precisa fazer nada além de registrar a
   visita — a notificação ao cliente é automática.
4. Se o cliente não tiver telefone cadastrado, a visita é registrada
   normalmente e apenas não há notificação (a tool retorna
   `cliente_notificado: false`, e o agente pode avisar o técnico disso).

### Comandos por voz (transcrição de áudio)

O técnico também pode mandar um áudio em vez de digitar. `worker/main.py`
detecta `mimetype` iniciando com `audio/`, baixa o arquivo do WAHA e chama
`worker/media.py::download_and_transcribe_audio`, que transcreve via
Whisper (`whisper-large-v3-turbo`, `language="pt"`) **hospedado na
Groq, não na OpenAI** — mesma família de modelo, mas ~9x mais barato por
minuto de áudio ($0.04/h vs. ~$0.36/h do `whisper-1` da OpenAI), com
queda pequena de acurácia (WER ~12% vs ~10%). O chat/agente (tool calling,
`worker/agent.py`) continua na OpenAI — só a transcrição trocou de
provedor, decisão de custo, já que transcrição de áudio é cobrada por
minuto processado independente de qual LLM está por trás. A Groq expõe
uma API compatível com o SDK da OpenAI (mesmo formato de chamada), então
o client é só um `AsyncOpenAI` apontando para o `base_url` deles
(`https://api.groq.com/openai/v1`) — sem precisar de um SDK novo.

O áudio em si **não é persistido** — só a transcrição em texto, que
substitui o texto original da mensagem e segue o fluxo normal, como se o
técnico tivesse digitado. Ou seja, um áudio como "registra visita do
João, pH 7.2, troquei o filtro" é processado exatamente como o comando
de texto equivalente, podendo disparar as mesmas tools
(`registrar_visita` etc).

Anexo (foto/documento/vídeo) e áudio são tratados de forma diferente na
mesma função (`_handle_incoming_media`): anexo é empilhado num buffer e a
mensagem termina ali (aguarda o comando de registrar a visita); áudio
transcrito segue direto para o agente como se fosse a mensagem original.
Qualquer outro tipo (ex: sticker, contato, localização) é silenciosamente
ignorado.

**Sobre o storage**: o bucket é privado — nenhuma política de leitura
pública. O que persiste no banco é a *key* do objeto (permanente); a URL
de acesso é sempre gerada sob demanda e expira em 15 min, o suficiente
para o WAHA baixar o anexo e reenviá-lo ao cliente logo após o registro
da visita. Isso evita expor os anexos indefinidamente por uma URL que
vazou ou ficou em algum log. Anexos são limitados a 20MB
(`MAX_ATTACHMENT_SIZE_BYTES`), rejeitados durante o próprio download em
streaming (não carrega o excesso em memória antes de recusar).

Em produção, se o endpoint interno do storage (usado para `put_object`)
for diferente do domínio público (comum com CDN na frente de S3/R2),
configure `S3_PRESIGN_ENDPOINT_URL` com o domínio público — é esse host
que entra na URL assinada que o WAHA de fato vai acessar. Em dev, deixe
vazio: worker e WAHA estão na mesma rede Docker e alcançam o Garage interno
diretamente.

### Storage S3: Garage (não MinIO)

O storage S3-compatible do projeto é o **Garage**
(garagehq.deuxfleurs.fr), não MinIO — a MinIO descontinuou suas imagens
Docker públicas em set/2026 (`pull access denied` tanto no Docker Hub
quanto no quay.io, confirmado em teste direto; mudança de modelo de
negócio deles, não um problema temporário). Garage foi a alternativa
escolhida entre as avaliadas (Garage, SeaweedFS, mirror de comunidade)
por ser a mais leve e simples de automatizar.

- **`garage.toml`** (raiz do repo): config do modo single-node — adequado
  para dev/self-host simples, **não** é uma configuração de alta
  disponibilidade (`replication_factor = 1` não sobrevive à perda do
  único nó).
- O serviço `garage` no compose roda com `/garage server --single-node
  --default-bucket`: essa flag cria automaticamente a access key, o
  bucket e a permissão de leitura/escrita no primeiro start, usando
  valores **determinísticos** vindos de `GARAGE_DEFAULT_ACCESS_KEY`/
  `GARAGE_DEFAULT_SECRET_KEY`/`GARAGE_DEFAULT_BUCKET` (mapeados de
  `S3_ACCESS_KEY`/`S3_SECRET_KEY`/`S3_BUCKET`) — sem precisar de um passo
  manual de init (`garage bucket create` etc), e idempotente (rodar de
  novo não recria).
- **`S3_REGION` é obrigatório e precisa bater com `s3_region` no
  `garage.toml`** (default `"garage"` nos dois lados) — sem isso, toda
  chamada S3 falha com `AuthorizationHeaderMalformed` (confirmado em
  teste manual: o boto3 assina a requisição com a região configurada no
  client, e o Garage rejeita se não bater com a região do servidor).
  MinIO não tinha esse requisito — é a única diferença de comportamento
  que exigiu mudança em `worker/media.py` (adicionado `region_name=S3_REGION`
  nos dois clients boto3).
- Porta externa mantida em `9000` (mesma do MinIO antes) por
  conveniência, mas a porta **interna** do container mudou: Garage expõe
  a API S3 em `3900`, não `9000` — `S3_ENDPOINT_URL` dentro da rede
  Docker é `http://garage:3900`, não `http://garage:9000`.
- Healthcheck usa `garage status` (via CLI dentro do próprio container)
  — a imagem `dxflrs/garage` não vem com healthcheck nativo, então isso
  foi adicionado explicitamente no compose.

Tudo isso foi validado com testes manuais reais antes de aplicar: subiu
o container isolado, confirmou boto3 (put/get/presigned URL) funcionando
contra ele, depois confirmou de novo via `docker compose up` usando as
credenciais reais do `.env` do projeto.

### Portal de assinatura (trocar cartão, ver fatura, cancelar)

O técnico gerencia a própria assinatura pelo próprio WhatsApp — não existe
uma página de conta separada. Quando ele pede algo como "gerenciar minha
assinatura", "trocar cartão" ou "ver minha fatura", o agente chama a tool
`gerenciar_assinatura` (`worker/agent.py`), que faz uma chamada HTTP
interna para `POST /api/stripe/portal` (`onboarding/app/api/stripe/portal/route.ts`).
Essa rota cria uma sessão do **Stripe Customer Portal** para o
`stripe_customer_id` do tenant e devolve a URL, que o agente repassa ao
técnico. O link do Customer Portal é de uso único e expira sozinho —
não precisa de autenticação adicional da nossa parte.

A chamada usa `ONBOARDING_INTERNAL_URL` (default `http://onboarding:3001`,
resolvido pelo nome do serviço na rede Docker do compose) — variável
separada de `ONBOARDING_URL` (usada nos textos de mensagem, aponta para
fora do container).

### Cobrança do cliente final (Stripe Connect)

Três fluxos de dinheiro **completamente separados**, cada um com sua
própria conta/rota/webhook — não confundir:

1. **Assinatura do técnico com a PoolFluxData** (já existia): Stripe
   Checkout na conta **principal** da plataforma, gerenciável pelo
   Customer Portal (seção acima).
2. **Cadastro de recebimento do técnico** (novo): o técnico ganha uma
   sub-conta **Stripe Connect Express** vinculada à conta da plataforma.
   Quando ele pede para configurar pagamentos, o agente chama a tool
   `conectar_pagamentos`, que faz `POST /api/stripe/connect/onboard`
   (`onboarding/app/api/stripe/connect/onboard/route.ts`). Essa rota cria
   a conta Connect (se ainda não existir — `stripe_connect_account_id`
   em `tenants`) e devolve um **Account Link** (KYC do Stripe: dados
   bancários, documentos). O link é de uso único e expira em minutos —
   sempre gerado na hora, nunca reaproveitado.
3. **Cobrança do cliente final** (novo): quando o técnico pede para
   cobrar um cliente, o agente chama a tool `cobrar_cliente`, que grava
   uma linha em `cobrancas` e chama `POST /api/cobranca`
   (`onboarding/app/api/cobranca/route.ts`). Essa rota cria uma Checkout
   Session **na conta Connect do técnico** (`{ stripeAccount:
   connect_account_id }` — destination charge), com
   `application_fee_amount` calculado automaticamente
   (`PLATFORM_FEE_PERCENT`, default 7%) retido para a plataforma. O
   dinheiro do cliente final cai direto na conta do técnico — a
   PoolFluxData nunca segura ou repassa esse dinheiro manualmente.

**Confirmação de que a conta está pronta**: o Stripe manda
`account.updated` conforme o técnico completa o onboarding; quando
`charges_enabled` vira `true`, o webhook dedicado
(`onboarding/app/api/stripe/connect/webhook/route.ts`) marca
`stripe_connect_ready = true` e avisa o técnico por WhatsApp. `cobrar_cliente`
recusa gerar cobrança antes disso (retorna o erro, e a cobrança já criada
no banco fica pendente de link — pode tentar de novo depois).

**Confirmação de pagamento**: o mesmo webhook Connect trata
`checkout.session.completed` (que chega com `event.account` preenchido
para eventos de contas conectadas) e marca a `cobranca` como `pago`,
avisando o técnico.

**Por que um endpoint de webhook separado do principal**
(`/api/stripe/connect/webhook` vs `/api/stripe/webhook`): o Stripe
recomenda — e no caso de `account.updated` praticamente exige — configurar
um endpoint dedicado para eventos Connect no dashboard (Connect >
Webhooks), com um signing secret próprio (`STRIPE_CONNECT_WEBHOOK_SECRET`,
diferente de `STRIPE_WEBHOOK_SECRET`). Misturar os dois no mesmo endpoint
funciona tecnicamente mas foge do padrão e dificulta debugar qual conta
gerou qual evento.

### Cobrança mensal recorrente automática

`worker/scheduler.py` — um **processo separado** do worker (mesma imagem
Docker, só troca o comando), rodando via APScheduler (`CronTrigger`) uma
vez por dia (`GERAR_COBRANCAS_HORA`, default 6h). Não consome a fila
RabbitMQ nem fala com o LLM — só toca banco e HTTP interno — então não
compete com o worker por `PREFETCH_COUNT` nem trava se o LLM estiver
lento, e continua funcionando se o worker cair (e vice-versa).

Todo dia, `gerar_cobrancas_do_dia`:

1. Para cada tenant `ativo`, busca piscinas com `dia_cobranca` igual ao
   dia de hoje **e** `valor_mensal` preenchido (as duas condições
   precisam estar satisfeitas — ver `cadastrar_piscina`).
2. Pula piscinas que já têm uma cobrança criada neste mês
   (`date_trunc('month', c.created_at) = date_trunc('month', now())`) —
   **idempotente**: rodar duas vezes no mesmo dia (reinício do
   container, por exemplo) não duplica cobrança nem reenvia notificação
   (confirmado em teste manual contra Postgres real).
3. Para as que restam, chama a mesma `criar_cobranca_e_gerar_link` usada
   pela tool `cobrar_cliente` — extraída para `worker/billing.py`
   (módulo sem dependência do Agno) de propósito: `agent.py` constrói um
   `Agent`/`RedisDb` no nível do módulo, e importar isso só para reusar
   uma função obrigaria o scheduler a inicializar o LLM/Redis à toa
   (confirmado: o scheduler roda sem `REDIS_URL`/`OPENAI_API_KEY` no
   ambiente depois da extração).
4. Notifica o técnico por WhatsApp com o link de pagamento gerado. Se a
   conta Connect do tenant ainda não estiver pronta, a cobrança fica
   registrada no banco mesmo assim (sem link) — o técnico consegue gerar
   o link depois, manualmente, via `cobrar_cliente`.

**Fuso horário**: o `CronTrigger` roda no fuso do container. Garanta
`TZ=America/Sao_Paulo` (ou o fuso correto) no ambiente de produção, senão
a rotina dispara no horário UTC do host.

### Relatórios e sugestão de dosagem

Duas tools em `worker/agent.py`, ambas puramente de leitura (não alteram
dado nenhum):

- **`relatorio_consumo_produtos`**: agrega, para os últimos N dias
  (padrão 30, opcionalmente filtrado por nome de cliente) — quantidade
  de visitas concluídas, consumo total por produto (soma de
  `visita_produtos.quantidade`, agrupado por produto) e faturamento
  recebido (soma de `cobrancas.valor` onde `status = 'pago'`, por
  `pago_em`, não por `created_at` — importa a data em que o dinheiro
  entrou, não a data em que a cobrança foi criada). Não existe uma rota
  de "relatório" formal: o LLM já tem a tool para responder isso em
  linguagem natural sob demanda ("quanto eu faturei este mês?", "quanto
  cloro eu usei na casa do João?").
- **`sugerir_dosagem`**: busca o `checklist` da última visita concluída
  de uma piscina e compara cada parâmetro (`ph`, `cloro_livre`,
  `alcalinidade`) contra uma faixa ideal de referência
  (`_FAIXAS_IDEAIS`) — sinalizando os que estão fora. Também traz a
  média histórica de cada produto usado nessa piscina (`avg` sobre
  `visita_produtos`), como contexto para o LLM sugerir uma dosagem em
  linguagem natural. As faixas são um ponto de partida objetivo, não uma
  tabela de dosagem exata (isso varia por volume/produto/marca) — o
  texto final da sugestão fica a cargo do modelo, não de uma regra fixa
  no código. Retorna erro se a piscina não tem nenhuma visita concluída
  com checklist ainda.

Ambas testadas contra Postgres real com dados que exercitam os casos
importantes: filtro por cliente isolando corretamente outras visitas do
mesmo período, produtos de visitas fora da janela de dias não entrando
no agregado, parâmetro dentro da faixa não sendo sinalizado
erroneamente, e o caso de piscina sem histórico.

### Rate limiting

Dois limites independentes:

- **Envio de OTP** (`onboarding/app/api/otp/send/route.ts`): no máximo 3
  códigos por número a cada 15 minutos, contado direto na tabela
  `onboarding_otps` (sem infra nova). Evita gasto de mensagens de
  WhatsApp em loop e reduz a superfície de enumeração de números.
- **Mensagens por tenant no worker** (`worker/main.py::_check_tenant_rate_limit`):
  no máximo 20 mensagens por tenant a cada 60 segundos, via **sliding
  window exata** num Redis sorted set. A lógica inteira (remover
  entradas fora da janela, contar, decidir, adicionar) roda num único
  Lua script avaliado atomicamente no servidor (`EVAL`) — um pipeline
  comum (mesmo com `transaction=True`) não seria atômico o suficiente
  aqui: entre o comando que conta e o que adiciona, várias mensagens
  concorrentes do mesmo tenant (processadas por workers diferentes)
  poderiam todas ler a contagem antiga e todas passarem do limite
  (confirmado em teste manual: 20 chamadas simultâneas todas passavam
  sem o Lua script; com ele, exatamente 5 de 20 passam com limite=5).
  Quando excede, o worker responde pedindo para aguardar, sem chamar o
  agente — e a mensagem que excedeu não é contabilizada, para não deixar
  o tenant preso incrementando o contador indefinidamente.

### Retry e alertas na DLQ

`worker/main.py::process_message` tenta processar cada mensagem até
`MAX_PROCESSING_ATTEMPTS` (3) vezes, com backoff exponencial (1s, 2s, 4s)
entre tentativas, antes de deixar a exceção propagar. Isso cobre falhas
transitórias (timeout de rede, erro momentâneo de uma API externa) sem
perder a mensagem nem exigir intervenção manual.

Se todas as tentativas falharem, `_send_dlq_alert` decide primeiro se
deve de fato alertar (`_should_send_dlq_alert`): no máximo um alerta por
tenant a cada `DLQ_ALERT_DEDUP_WINDOW_SECONDS` (15 min) — um tenant com
erro recorrente (ex: bug numa tool que sempre falha para os dados dele)
não gera um alerta por mensagem. O dedup usa `SET NX` no Redis para
decidir atomicamente qual chamada "ganha o direito" de alertar (evita que
duas falhas quase simultâneas do mesmo tenant escapem ambas do dedup), e
um contador separado (sem TTL próprio, limpo via `GETDEL` no próximo
alerta) acumula quantas ocorrências foram suprimidas — o próximo alerta
enviado relata isso ("+N ocorrência(s) similar(es) suprimida(s)").

Quando o alerta passa pelo dedup, vai para o **Slack**
(`SLACK_WEBHOOK_URL`, um Incoming Webhook — crie um em
https://api.slack.com/messaging/webhooks) e, se configurado, também para
o **WhatsApp** (`ALERT_WHATSAPP_ID`); sem nenhum dos dois, só para o log
do worker. Só depois de tentar os alertas a exceção propaga, `aio_pika`
rejeita a mensagem (`message.process()` faz isso automaticamente ao sair
com exceção) e o dead-letter-exchange já configurado a encaminha para
`agent.dlq`.

## Rodando localmente

```bash
cp .env.example .env
# editar .env com OPENAI_API_KEY e chaves do Stripe (modo teste)

docker compose up --build
```

`webhook/` e `worker/` usam **uv** como gerenciador de pacotes Python
(mesmo padrão dos outros projetos deste repositório) — dependências em
`pyproject.toml`, travadas em `uv.lock`. Os Dockerfiles rodam `uv sync
--locked --no-dev` no build; para rodar localmente fora do Docker:

```bash
cd worker && uv sync --locked && uv run python main.py
cd webhook && uv sync --locked && uv run uvicorn main:app --reload
```

Serviços:
- WAHA: http://localhost:3000 — a imagem `devlikeapro/waha` só publica
  build `linux/amd64`; em Mac Apple Silicon (M1-M4) o compose já força
  `platform: linux/amd64` (emulação via Rosetta/QEMU) nesse serviço.
  Avaliado trocar para Evolution API (tem build arm64 nativo), mas
  descartado: a partir da v2.4.0 ela exige ativação contra um servidor
  de licenciamento externo deles, dependência nova que não compensa só
  para resolver um problema de ambiente de dev. Confirme que "Use
  Rosetta for x86/amd64 emulation" está habilitado em Docker Desktop >
  Settings > General, senão o pull/start falha com "no matching
  manifest for linux/arm64/v8".

  Dashboard web: http://localhost:3000/dashboard, login
  `WAHA_DASHBOARD_USERNAME`/`WAHA_DASHBOARD_PASSWORD` (default
  `admin`/`dev-local-dashboard`). Ele também pede a API key
  (`WAHA_API_KEY`) separadamente do login — **é preciso configurar
  `WAHA_API_KEY_PLAIN` com o mesmo valor de `WAHA_API_KEY`** (já feito no
  compose), senão as chamadas que o dashboard faz em nome do navegador
  voltam 401 mesmo com a API funcionando normal via curl. Se isso
  acontecer mesmo com as duas variáveis certas, o dashboard pode ter uma
  API key antiga salva no `localStorage` do navegador de uma tentativa
  anterior — limpe em DevTools > Application > Local Storage >
  `localhost:3000` (ou teste numa aba anônima) e informe a key de novo.
- RabbitMQ management: http://localhost:15672 (poolflux/poolflux)
- Postgres: localhost:5432 (poolflux/poolflux/poolfluxdata)
- Onboarding (página de assinatura): http://localhost:3001/assinar
- Garage (API S3): http://localhost:9000 — sem console web (diferente do
  MinIO); para inspecionar o storage, use a CLI: `docker compose exec
  garage /garage -c /etc/garage.toml bucket list`

### Testando o webhook do Stripe localmente

O Stripe precisa alcançar `/api/stripe/webhook` para confirmar pagamentos.
Use a Stripe CLI para encaminhar eventos ao ambiente local:

```bash
stripe listen --forward-to localhost:3001/api/stripe/webhook
# copie o "whsec_..." impresso para STRIPE_WEBHOOK_SECRET no .env
```

Crie um produto/preço recorrente no dashboard (modo teste) e use o
`price_id` gerado em `STRIPE_PRICE_ID`.

### Conectar o WhatsApp no WAHA

```bash
curl -X POST http://localhost:3000/api/sessions/start \
  -H "X-Api-Key: dev-local-key" \
  -H "Content-Type: application/json" \
  -d '{"name": "default"}'
```

Depois acesse `http://localhost:3000/api/sessions/default/auth/qr` para
escanear o QR code e conectar o número central.

### Cadastrar um técnico manualmente (bypass do onboarding, útil em dev)

```sql
insert into tenants (nome, status) values ('Técnico Teste', 'ativo') returning id;
insert into tenant_phones (tenant_id, whatsapp_id, verified_at)
  values ('<id-acima>', '5511999998888@c.us', now());

-- cliente com telefone, para testar a notificação automática pós-visita
insert into clientes (tenant_id, nome, telefone)
  values ('<id-acima>', 'João Silva', '5511988887777') returning id;
insert into piscinas (tenant_id, cliente_id, apelido)
  values ('<id-acima>', '<id-cliente-acima>', 'Piscina principal');
```

O fluxo real (recomendado) é acessar `/assinar` e passar pelo onboarding
completo — ver seção abaixo.

## Produção (servidor com HTTPS)

`docker-compose.prod.yml` é uma sobreposição do compose base para um servidor
real. O que muda: só o **Caddy** publica portas (80/443, HTTPS automático via
Let's Encrypt); Postgres, Redis, RabbitMQ, Garage, webhook e onboarding ficam
só na rede interna; o dashboard do WAHA e a UI do RabbitMQ escutam apenas em
`127.0.0.1`; nenhuma senha ou chave padrão de dev (variável ausente => o
compose se recusa a subir); modo de teste manual desligado; logs com rotação.

Requisitos: VPS Linux **x86_64** (o WAHA só tem build amd64 estável), 4 GB de
RAM, Docker com Compose >= 2.24, um domínio com registro A apontando para o
servidor e as portas 80 e 443 liberadas.

```bash
git clone <repo> /opt/poolfluxdata && cd /opt/poolfluxdata
scripts/prod-init.sh                 # cria .env.prod com os segredos de infraestrutura
nano .env.prod                       # DOMAIN, ACME_EMAIL, OpenAI, Groq, Stripe
docker compose --env-file .env.prod -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose --env-file .env.prod -f docker-compose.yml -f docker-compose.prod.yml \
  exec onboarding npx node-pg-migrate -j sql up      # cria/atualiza o banco
```

Depois do primeiro `up`:

1. **Stripe**: crie o preço de R$ 99,90/mês (`STRIPE_PRICE_ID`) e dois
   webhooks apontando para `https://DOMAIN/api/stripe/webhook` e
   `https://DOMAIN/api/stripe/connect/webhook`, copiando os `whsec_...` para o
   `.env.prod`.
2. **WhatsApp**: o dashboard do WAHA não é público. Abra um túnel e escaneie o
   QR code: `ssh -L 3000:localhost:3000 usuario@servidor` e acesse
   `http://localhost:3000/dashboard` (usuário/senha do `.env.prod`).
3. Instale os timers do WAHA (seção abaixo).
4. Atualizações do projeto: `git pull` e o mesmo `up -d --build`, seguido do
   comando de migrations.

O `.env.prod` guarda segredos: fica fora do git (`.gitignore`) e com permissão
600. **Backups ainda não estão automatizados**: faça cópia periódica dos
volumes `pgdata` (use `pg_dump`) e `garage_data`.

## Atualização automática do WAHA

O WAHA é a ponte com o WhatsApp: se ele ficar parado, o assistente não recebe
nem responde mensagens. `scripts/waha-ops.sh` cuida disso sem intervenção.

- **`update`** (diário, 04:00): consulta o Docker Hub pela tag `latest-AAAA.M.P`
  mais nova, **baixa a imagem com o serviço ainda rodando**, troca a versão
  fixada no `docker-compose.yml`, recria só o container do WAHA e espera ele
  responder e a sessão do WhatsApp voltar a `WORKING`. Se não voltar em 3
  minutos, **reverte sozinho** para a versão anterior e avisa.
- **`watch`** (a cada 2 min): se o WAHA não responde em 2 verificações seguidas,
  reinicia; se a sessão está `STOPPED`/`FAILED`, inicia; se pede QR code, só
  avisa (exige escanear de novo no dashboard).
- Avisos vão para o log do systemd e, se `SLACK_WEBHOOK_URL` estiver no `.env`,
  para o Slack (no máximo 1x/hora por tipo de problema).
- O compose define `WHATSAPP_RESTART_ALL_SESSIONS=True`: sem isso, qualquer
  reinício do container deixaria a sessão parada.

Instalação no servidor (Linux, systemd). Ajuste `/opt/poolfluxdata` nos
arquivos `.service` para o caminho real do projeto:

```bash
sudo cp scripts/systemd/waha-*.service scripts/systemd/waha-*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now waha-update.timer waha-watch.timer
systemctl list-timers 'waha-*'          # confere os próximos disparos
journalctl -u waha-update -u waha-watch # histórico
```

Testar sem alterar nada: `scripts/waha-ops.sh update --dry-run`. Em outro
ambiente, as variáveis `WAHA_BASE_URL`, `WAHA_SESSION` e `WAHA_HEALTH_TIMEOUT`
ajustam endereço, nome da sessão e prazo de espera.

**Limite:** a atualização recria o container, então há uma interrupção de
alguns segundos a poucos minutos (a sessão reconectando). Por isso roda de
madrugada. Mensagens enviadas pelos técnicos nesse intervalo podem chegar
atrasadas ou, em casos raros, não chegar ao assistente (não testei esse
comportamento).

## Custo de LLM: modelo principal e comparação de alternativas

O agente usa **`gpt-4.1-mini`** (via OpenAI) para chat/tool-calling —
trocado do `gpt-4.1` original por custo: ~5x mais barato ($0.40/$1.60
vs. $2.00/$8.00 por 1M tokens input/output), mesmo provedor/SDK, sem
mudança de código além do `MODEL_ID`. Adequado para este agente porque a
tarefa é extrair intenção + parâmetros de mensagens curtas para chamar a
tool certa — não exige raciocínio complexo, perfil onde um modelo
"mini/flash" costuma performar quase tão bem quanto o modelo grande. A
transcrição de áudio já tinha sido movida para a Groq pelo mesmo motivo
(ver seção "Comandos por voz" acima).

`eval/` tem um script de comparação (`run_comparacao.py`) que roda uma
bateria de ~15 mensagens típicas/ambíguas de técnico contra modelos
candidatos e mede se cada um chama a tool certa com os argumentos
certos — não é seguro trocar o LLM principal só pelo preço sem validar
isso, já que erro de tool-calling vira dado errado gravado no banco do
técnico, de forma silenciosa. Ver `eval/README.md` para rodar (inclui
`gpt-4.1-mini` marcado como atual e `gpt-4.1` como anterior, útil para
comparação retroativa se algo parecer errado em produção, além de Llama
4 Scout via Groq e Gemini 2.5 Flash-Lite como próximos candidatos de
custo ainda menor).

**Ainda não rodado com chaves reais** (nenhuma disponível no ambiente em
que a troca foi feita) — a decisão de usar `gpt-4.1-mini` seguiu a
recomendação de menor risco (mesma família de modelo do provedor já
validado, mudança de uma linha), não um resultado medido do eval. Rode
`eval/run_comparacao.py` e observe o comportamento real em produção
(sobretudo em mensagens informais/ambíguas) antes de considerar essa
troca definitivamente validada.

## Decisões de arquitetura

- **Fila única, não uma fila por tenant**: com a meta de 1.000+ tenants,
  declarar uma fila do RabbitMQ por tenant não escala na topologia do
  broker. Em vez disso, uma fila única (`agent.inbox`) consome tudo, e a
  ordenação de mensagens da mesma conversa é garantida por um lock Redis
  por `tenant_id` (não pela fila). Se for necessário paralelismo
  particionado no futuro, migrar para N filas fixas por hash do
  `tenant_id` (ex: 8 ou 16 filas) em vez de 1:1.
- **RLS no Postgres**: toda query de domínio depende de
  `SET app.tenant_id = '<uuid>'` estar setado na conexão. Isso é reforçado
  no nível do banco (policies), não só na aplicação — proteção extra
  contra bug que vaze dado entre tenants.
- **DLQ**: mensagens que falham processamento (exceção não tratada) vão
  para `agent.dlq` via dead-letter-exchange, para investigação manual.

## Pendências conhecidas (fora do escopo deste esqueleto)

- Tipos de mídia ainda não tratados: sticker, contato, localização são
  silenciosamente ignorados por `_handle_incoming_media` (foto, documento,
  vídeo e áudio já têm tratamento dedicado).
- Alertas de DLQ ainda não têm integração com PagerDuty/e-mail (só Slack
  via Incoming Webhook e WhatsApp) e o dedup é por tenant apenas — dois
  tenants diferentes com o mesmo erro de fundo (ex: uma tool com bug que
  afeta todo mundo) geram um alerta cada, não um único agregado.
- O sliding window do rate limiting por tenant guarda um membro por
  mensagem no sorted set (`ZADD`), o que é barato para o limite atual (20
  mensagens/tenant/60s → no máximo 20 membros por key), mas não
  escalaria bem se o limite fosse ordens de grandeza maior.

## Roadmap (comparado a um produto similar já em produção no mesmo domínio)

Itens identificados comparando este protótipo (100% conversacional via
WhatsApp) com um app técnico-operado (Rails/PWA) do mesmo nicho — não é
paridade 1:1 (são modelos de interação diferentes), mas gaps reais onde o
outro produto resolve um problema que este ainda não cobre:

- ~~Cobrança do cliente final via Stripe Connect~~ — **implementado**, ver
  seção "Cobrança do cliente final (Stripe Connect)" acima.
- ~~Geração automática de cobrança mensal recorrente~~ — **implementado**,
  ver seção "Cobrança mensal recorrente automática" acima
  (`worker/scheduler.py`).
- ~~Relatórios~~ — **implementado**, ver seção "Relatórios e sugestão de
  dosagem" acima (`relatorio_consumo_produtos`).
- ~~Sugestão de dosagem~~ — **implementado**, ver seção "Relatórios e
  sugestão de dosagem" acima (`sugerir_dosagem`).

Todos os itens identificados na comparação inicial com o produto do mesmo
nicho foram implementados.
