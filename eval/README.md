# Comparação de modelos LLM (tool-calling)

Script para comparar diferentes modelos LLM na mesma bateria de decisões
de tool-calling do agente PoolFluxData, antes de trocar o modelo em
produção por custo. **Não faz parte do runtime** — não é implantado, não
roda em `docker-compose.yml`, é só uma ferramenta de decisão.

## Por que este teste existe

Trocar o LLM principal só pelo preço, sem validar, é arriscado: tool
calling ruim quebra o agente de forma sutil (tool errada, argumentos
errados) — muito pior que "resposta um pouco pior", porque pode gravar
dado errado no banco sem ninguém perceber na hora. Este script roda a
mesma bateria de mensagens típicas (e propositalmente ambíguas) contra
cada modelo candidato e mede se cada um chama a tool certa com os
argumentos certos.

## O que ele testa

- `casos_teste.py`: 23 mensagens de técnico, incluindo casos ambíguos. Por exemplo, "amanhã vou na piscina do João" deve chamar `schedule_visit`, não `register_visit`.
- `tools_spy_current.py`: as 25 ferramentas atuais de `worker/agent.py`, com nomes, argumentos visíveis ao modelo e descrições alinhados às reais. `RunContext` é injetado pelo Agno e não faz parte do schema visível. As spies registram chamadas e retornam fixtures, sem acessar banco ou serviços externos.
- O `SYSTEM_PROMPT` é importado diretamente de `worker/agent.py` para refletir o prompt de produção.
- Cada caso declara `lookup_esperado` quando depende de dados de cliente, piscina ou visita. O runner exige que esse lookup ocorra antes da ação final, no mesmo turno.
- Para a cobrança sem confirmação, o runner permite buscas read-only, mas proíbe `charge_client` e `send_payment_link_to_client`. Também exige que a resposta pergunte explicitamente se deve gerar a cobrança e mencione João e R$ 150.
- O runner aplica o mesmo roteador de ferramentas do worker e valida, antes de chamar qualquer modelo, que a ferramenta final, o lookup obrigatório e as ferramentas proibidas ainda estejam no grupo selecionado.
- O worker emite uma linha `agent_usage` com contagens de tokens, tokens de cache, custo informado pelo provedor, duração e grupo escolhido; nenhum texto de mensagem é incluído.

## Rodando

Importar `worker/agent.py` (só para pegar `SYSTEM_PROMPT`) puxa também
`worker/media.py`, e juntos exigem estas variáveis no ambiente mesmo que
o eval não as use de fato (a construção do módulo acontece no nível do
arquivo, antes de qualquer código rodar) — pode usar valores fake para
as que não forem sua chave real de teste:

- `REDIS_URL`, `WAHA_BASE_URL`, `WAHA_API_KEY`, `S3_ENDPOINT_URL`,
  `S3_ACCESS_KEY`, `S3_SECRET_KEY` — fake serve, nada disso é chamado.
- `OPENAI_API_KEY`, `GROQ_API_KEY` — precisam ser reais **se** você quer
  testar os modelos desses provedores (senão o candidato correspondente
  é pulado com aviso, mas o import do módulo ainda exige a env var
  presente, mesmo que vazia/fake).
- `GOOGLE_API_KEY` (ou `GEMINI_API_KEY`) — só é lida pelo script do
  eval, não pelo `worker/agent.py`, então pode ficar de fora se não for
  testar Gemini.

```bash
cd eval
uv sync

REDIS_URL=redis://localhost:6379/0 \
WAHA_BASE_URL=http://localhost:3000 WAHA_API_KEY=x \
S3_ENDPOINT_URL=http://localhost:9000 S3_ACCESS_KEY=x S3_SECRET_KEY=x \
OPENAI_API_KEY=sk-... \
GROQ_API_KEY=gsk_... \
GOOGLE_API_KEY=... \
uv run python run_comparacao.py
```

Cada modelo só roda se a chave correspondente estiver configurada —
sem `GROQ_API_KEY` válida, por exemplo, o Llama 4 Scout é pulado com um
aviso, sem quebrar o restante do teste. `OPENAI_API_KEY` real é
necessária de qualquer forma para testar `gpt-4.1`/`gpt-4.1-mini`.

**Limitação conhecida**: a checagem de "chave configurada" só olha se a
env var está presente/não-vazia, não se o valor é uma chave real —
então, se você usar um valor fake em `OPENAI_API_KEY` só para satisfazer
o import de `worker/media.py` (que exige a variável mesmo sem usá-la)
mas não quiser de fato testar os modelos OpenAI, o script vai tentar
rodá-los e cada caso vai falhar com "exceção ao rodar" (erro de
autenticação da API) em vez de ser pulado. Não é um bug perigoso — só
gera ruído na saída — mas se quiser testar só um provedor, é mais limpo
comentar a chamada correspondente em `_build_candidatos()` do que confiar
na detecção automática.

## Lendo o resultado

Para cada caso, o resultado considera a ferramenta final, o lookup obrigatório, os argumentos-chave e, quando definido, o conteúdo da resposta.
- ✅ todas as verificações do caso passaram
- 🟡 ferramenta final correta, mas lookup, argumentos ou resposta falharam
- ❌ ferramenta final incorreta, nenhuma ferramenta chamada ou ação proibida

O resumo final mostra, por modelo, `X/23` acertos da ferramenta esperada e `X/23` casos completos (ferramenta + lookup + argumentos + resposta).

## Depois de rodar

Se um modelo mais barato acertar perto de 100% (mesma faixa do
`gpt-4.1` atual), a troca em produção é só mudar `MODEL_ID` em
`worker/agent.py` (e, se mudar de provedor, o import de
`agno.models.*` e a variável de API key correspondente no
`docker-compose.yml`/`.env.example`). Se ficar visivelmente pior em
algum caso — principalmente nos casos ambíguos — vale considerar manter
o modelo atual para esse agente específico mesmo custando mais, já que
erro de tool-calling aqui vira dado errado no banco do técnico.
