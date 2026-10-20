"""Registro do consumo de IA por tenant (tabela llm_usage, lida pelo painel admin).

Módulo sem dependência do Agno, como billing.py, para o teste rodar offline.
"""

import ast
import json
import re

import asyncpg

# US$ por 1M de tokens: (entrada, entrada em cache, saída). Fonte: tabela pública
# da OpenAI (conferir em platform.openai.com/docs/pricing). Modelo fora da tabela
# grava custo zero, e o painel mostra os tokens mesmo assim.
PRICES_PER_MILLION = {
    "gpt-4.1-mini": (0.40, 0.10, 1.60),
}


# Transcrição na Groq: US$ por hora de áudio, com cobrança mínima de 10 s por requisição.
# Fonte: página de preços da Groq (conferir em groq.com/pricing).
AUDIO_PRICE_PER_HOUR = {
    "whisper-large-v3-turbo": 0.04,
    "whisper-large-v3": 0.111,
}
AUDIO_MIN_BILLED_SECONDS = 10


def compute_audio_cost_usd(model: str, seconds: float) -> float:
    price = AUDIO_PRICE_PER_HOUR.get(model)
    if price is None:
        return 0.0
    return round(max(float(seconds or 0), AUDIO_MIN_BILLED_SECONDS) * price / 3600, 6)


def compute_cost_usd(model: str, input_tokens, output_tokens, cache_read_tokens) -> float:
    """input_tokens já INCLUI os tokens lidos do cache (formato da OpenAI: o log
    mostra cache_read_tokens sempre menor que input_tokens), então o cache é
    cobrado à taxa menor e só o resto à taxa cheia."""
    prices = PRICES_PER_MILLION.get(model)
    if prices is None:
        return 0.0
    price_in, price_cached, price_out = prices
    input_tokens = int(input_tokens or 0)
    cached = min(int(cache_read_tokens or 0), input_tokens)
    output_tokens = int(output_tokens or 0)
    cost = (
        (input_tokens - cached) * price_in
        + cached * price_cached
        + output_tokens * price_out
    ) / 1_000_000
    return round(cost, 6)


_ERROR_HEAD = re.compile(r"""^\s*\{\s*['"]error['"]\s*:""")
# invalid_readings = a validação barrou uma leitura impossível de propósito: é proteção, não falha do agente.
_AMBIGUITY_KEYS = ("candidates", "charges", "awaiting_confirmation", "invalid_readings")


def _parse_result(result: str) -> dict | None:
    """O Agno entrega o resultado da ferramenta como o str() do dict Python (aspas simples), e só às
    vezes como JSON. Aceita os dois; devolve None se não for um dict que dê para ler."""
    try:
        parsed = json.loads(result)
    except ValueError:
        try:
            parsed = ast.literal_eval(result)
        except (ValueError, SyntaxError, MemoryError, RecursionError):
            return None
    return parsed if isinstance(parsed, dict) else None


def _error_text(result: str) -> str | None:
    """Mensagem de erro de um resultado de ferramenta, ou None se não for erro. Ambiguidade (candidatos
    para o técnico escolher) e pedido de confirmação NÃO são erro: é a conversa normal."""
    parsed = _parse_result(result)
    if parsed is not None:
        if "error" not in parsed or any(key in parsed for key in _AMBIGUITY_KEYS):
            return None
        return str(parsed["error"])
    # Texto que não dá para ler como dict (ex.: contém Decimal(...) ou datetime(...)): ainda dá para
    # reconhecer {'error': ...} no começo.
    if _ERROR_HEAD.match(result) and not any(key in result for key in _AMBIGUITY_KEYS):
        return result[:200]
    return None


def summarize_tools(tools) -> tuple[list[str], int, str | None]:
    """(nomes das ferramentas chamadas, quantas devolveram erro, primeiro erro curto).

    Erro de verdade = a ferramenta levantou exceção (tool_call_error) ou devolveu {"error": ...}.
    Devolver candidatos/lista para o técnico escolher (ambiguidade) NÃO é erro: é a conversa
    normal ("qual das duas Marias?"). Os argumentos nunca entram: têm telefone e endereço."""
    names: list[str] = []
    errors = 0
    first: str | None = None
    for tool in tools or []:
        names.append(getattr(tool, "tool_name", None) or "?")
        failed = bool(getattr(tool, "tool_call_error", False))
        text = None
        result = getattr(tool, "result", None)
        if isinstance(result, str):
            message = _error_text(result)
            if message is not None:
                failed = True
                text = message
        if failed:
            errors += 1
            first = first or (text or str(result or "erro na ferramenta"))[:200]
    return names, errors, first


async def record_failure(pool: asyncpg.Pool, tenant_id: str | None, error: BaseException) -> None:
    """Mensagem que esgotou as tentativas e foi para a DLQ. Usa uma conexão própria do pool (fora
    da transação da mensagem, que já foi desfeita). Nunca levanta exceção."""
    if not tenant_id:
        return
    try:
        await pool.execute(
            """insert into llm_usage (tenant_id, kind, status, error)
               values ($1, 'failure', 'failed', $2)""",
            tenant_id, f"{type(error).__name__}: {error}"[:200],
        )
    except Exception as err:  # noqa: BLE001
        print(f"falha ao registrar erro da mensagem: {err}", flush=True)


async def record_usage(
    conn: asyncpg.Connection,
    tenant_id: str,
    *,
    kind: str = "llm",
    model: str | None = None,
    tool_group: str | None = None,
    input_tokens=0,
    output_tokens=0,
    cache_read_tokens=0,
    duration_ms: int | None = None,
    tools: list[str] | None = None,
    tool_errors: int = 0,
    error: str | None = None,
    audio_seconds: float | None = None,
) -> None:
    """Grava uma linha de uso. Nunca derruba a resposta ao técnico: o INSERT roda
    num savepoint (transação aninhada), então uma falha aqui não aborta a
    transação da mensagem."""
    if kind == "transcription":
        cost = compute_audio_cost_usd(model or "", audio_seconds or 0)
        duration_ms = int((audio_seconds or 0) * 1000)
    else:
        cost = compute_cost_usd(model or "", input_tokens, output_tokens, cache_read_tokens)
    try:
        async with conn.transaction():
            await conn.execute(
                """insert into llm_usage
                       (tenant_id, kind, model, tool_group, input_tokens, output_tokens,
                        cache_read_tokens, cost_usd, duration_ms, status, tools, tool_errors, error)
                   values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)""",
                tenant_id, kind, model, tool_group,
                int(input_tokens or 0), int(output_tokens or 0), int(cache_read_tokens or 0),
                cost, duration_ms, "tool_error" if tool_errors else "ok", tools or None,
                int(tool_errors or 0), error,
            )
    except Exception as err:  # noqa: BLE001 — telemetria não pode quebrar o atendimento
        print(f"falha ao registrar uso de IA: {err}", flush=True)
