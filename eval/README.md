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

- `casos_teste.py`: ~15 mensagens de técnico (diretas, informais,
  abreviadas, e alguns casos ambíguos de propósito — ex: "amanhã vou na
  piscina do João" precisa virar `agendar_visita`, não
  `registrar_visita`).
- `tools_spy.py`: mesma assinatura/docstring das 12 tools reais de
  `worker/agent.py`, mas sem banco — só registram a chamada (tool +
  argumentos) para comparação. Mantidas manualmente em paralelo às
  reais; se uma tool mudar de assinatura em produção, atualize aqui
  também.
- O `SYSTEM_PROMPT` é **importado direto** de `worker/agent.py` (não
  duplicado) — garante que o teste sempre reflete o prompt real.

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

Para cada caso, um dos três símbolos:
- ✅ tool certa **e** argumentos-chave certos
- 🟡 tool certa, mas algum argumento saiu errado/faltando
- ❌ tool errada (ou nenhuma tool foi chamada)

O resumo final mostra, por modelo, `X/15` acertos de tool e `X/15`
acertos completos (tool + args) — essa segunda coluna é a que importa
mais para decidir uma troca.

## Depois de rodar

Se um modelo mais barato acertar perto de 100% (mesma faixa do
`gpt-4.1` atual), a troca em produção é só mudar `MODEL_ID` em
`worker/agent.py` (e, se mudar de provedor, o import de
`agno.models.*` e a variável de API key correspondente no
`docker-compose.yml`/`.env.example`). Se ficar visivelmente pior em
algum caso — principalmente nos casos ambíguos — vale considerar manter
o modelo atual para esse agente específico mesmo custando mais, já que
erro de tool-calling aqui vira dado errado no banco do técnico.
