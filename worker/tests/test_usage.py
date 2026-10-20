"""Offline test of the AI usage recording (fake connection, no DB):
    python worker/tests/test_usage.py
"""

import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from usage import compute_audio_cost_usd, compute_cost_usd, record_failure, record_usage, summarize_tools  # noqa: E402


class FakeConn:
    def __init__(self, fail=False):
        self.rows, self.fail, self.savepoints = [], fail, 0

    def transaction(self):
        conn = self

        class Tx:
            async def __aenter__(self):
                conn.savepoints += 1

            async def __aexit__(self, *exc):
                return False

        return Tx()

    async def execute(self, query, *args):
        if self.fail:
            raise RuntimeError("banco fora")
        self.rows.append(args)


async def main():
    # custo: cache cobrado à taxa menor, só o resto à taxa cheia (gpt-4.1-mini)
    assert compute_cost_usd("gpt-4.1-mini", 1_000_000, 0, 0) == 0.40
    assert compute_cost_usd("gpt-4.1-mini", 1_000_000, 0, 1_000_000) == 0.10
    assert compute_cost_usd("gpt-4.1-mini", 0, 1_000_000, 0) == 1.60
    assert compute_cost_usd("gpt-4.1-mini", 3000, 50, 2000) == round((1000 * 0.4 + 2000 * 0.1 + 50 * 1.6) / 1e6, 6)
    # cache maior que a entrada (dado inconsistente) não gera custo negativo
    assert compute_cost_usd("gpt-4.1-mini", 100, 0, 500) >= 0
    # None vindo do provedor e modelo desconhecido
    assert compute_cost_usd("gpt-4.1-mini", None, None, None) == 0
    assert compute_cost_usd("modelo-novo", 1000, 1000, 0) == 0

    # grava uma linha por execução, dentro de um savepoint
    conn = FakeConn()
    await record_usage(conn, "t1", model="gpt-4.1-mini", tool_group="visits",
                       input_tokens=2617, output_tokens=37, cache_read_tokens=1152)
    assert len(conn.rows) == 1 and conn.savepoints == 1
    tenant, kind, model, group, tin, tout, tcache, cost, dur, status, tools, terr, err = conn.rows[0]
    assert (tenant, kind, model, group, tin, tout, tcache) == ("t1", "llm", "gpt-4.1-mini", "visits", 2617, 37, 1152)
    assert cost == compute_cost_usd("gpt-4.1-mini", 2617, 37, 1152) > 0
    assert (dur, status, tools, terr, err) == (None, "ok", None, 0, None)

    # com ferramentas, duração e erro: status vira tool_error; sem erro continua ok
    conn = FakeConn()
    await record_usage(conn, "t1", model="gpt-4.1-mini", input_tokens=10, duration_ms=1840,
                       tools=["search_client", "register_visit"], tool_errors=1, error="cliente não encontrado")
    row = conn.rows[0]
    assert row[8:] == (1840, "tool_error", ["search_client", "register_visit"], 1, "cliente não encontrado"), row

    # comando respondido sem LLM: tokens e custo zero
    conn = FakeConn()
    await record_usage(conn, "t1", kind="command")
    assert conn.rows[0][1] == "command" and conn.rows[0][4:8] == (0, 0, 0, 0.0)

    # falha no INSERT nunca propaga (não pode derrubar a resposta ao técnico)
    await record_usage(FakeConn(fail=True), "t1", model="gpt-4.1-mini", input_tokens=10)

    # ── classificação das ferramentas ──────────────────────────────────────────
    T = lambda name, result=None, err=False: SimpleNamespace(tool_name=name, result=result, tool_call_error=err)  # noqa: E731
    names, errors, first = summarize_tools([
        T("search_client", '{"id": "1", "name": "Maria"}'),
        T("register_visit", '{"visit_id": "v1", "client_notified": false}'),
    ])
    assert (names, errors, first) == (["search_client", "register_visit"], 0, None)
    # erro devolvido pela ferramenta conta, com a mensagem curta
    names, errors, first = summarize_tools([T("charge_client", '{"error": "valor R$ 99999 fora do permitido"}')])
    assert errors == 1 and first == "valor R$ 99999 fora do permitido", (errors, first)
    # exceção na ferramenta (tool_call_error) conta, mesmo sem JSON
    assert summarize_tools([T("list_schedule", "Traceback...", err=True)])[1] == 1
    # O Agno entrega o str() do dict Python (aspas simples), não JSON: foi o caso real que a 1ª versão errou
    names, errors, first = summarize_tools([T("mark_charge_paid", "{'error': \"não há cobrança em aberto para 'Zzzzz'\"}")])
    assert errors == 1 and first == "não há cobrança em aberto para 'Zzzzz'", (errors, first)
    assert summarize_tools([T("a", "{'error': 'x', 'candidates': [{'pool_id': '1'}]}")])[1] == 0
    assert summarize_tools([T("a", "{'awaiting_confirmation': True, 'confirmation_message': 'Confirma?'}")])[1] == 0
    assert summarize_tools([T("a", "{'paid': True, 'amount': 180.0}")])[1] == 0
    # resultado com tipos que não são literais (Decimal) não dá para ler como dict, mas o erro ainda é reconhecido
    assert summarize_tools([T("a", "{'error': 'valor inválido', 'valor': Decimal('1.5')}")])[1] == 1
    assert summarize_tools([T("a", "{'ok': True, 'valor': Decimal('1.5')}")])[1] == 0
    assert summarize_tools([T("a", "{'error': 'x', 'candidates': [Decimal('1')]}")])[1] == 0
    # a validação de leituras barrou de propósito: proteção, não erro do agente
    assert summarize_tools([T("register_visit", "{'error': 'NÃO registrei: pH 72 é impossível', 'invalid_readings': [{'key': 'ph'}]}")])[1] == 0
    # ambiguidade e confirmação são conversa normal, NÃO erro
    assert summarize_tools([T("register_visit", '{"error": "mais de uma piscina", "candidates": [{"pool_id": "a"}]}')])[1] == 0
    assert summarize_tools([T("mark_charge_paid", '{"error": "mais de uma cobrança", "charges": []}')])[1] == 0
    assert summarize_tools([T("charge_client", '{"awaiting_confirmation": true, "confirmation_message": "Confirma?"}')])[1] == 0
    # sem ferramentas / resultado que não é JSON / argumentos nunca entram
    assert summarize_tools(None) == ([], 0, None) and summarize_tools([T("x", "texto livre")])[1] == 0
    tool = T("register_client", '{"error": "x"}')
    tool.tool_args = {"phone": "11999998888", "address": "Rua das Flores 45"}
    out = repr(summarize_tools([tool]))
    assert "11999998888" not in out and "Rua das Flores" not in out, out
    assert len(summarize_tools([T("a", '{"error": "' + "e" * 500 + '"}')])[2]) == 200

    # ── falha definitiva da mensagem (DLQ) ─────────────────────────────────────
    class FakePool:
        def __init__(self, fail=False):
            self.rows, self.fail = [], fail

        async def execute(self, query, *args):
            if self.fail:
                raise RuntimeError("banco fora")
            self.rows.append((query, args))

    pool = FakePool()
    await record_failure(pool, "t1", ValueError("resposta inválida do modelo"))
    assert len(pool.rows) == 1 and "'failure'" in pool.rows[0][0]
    assert pool.rows[0][1] == ("t1", "ValueError: resposta inválida do modelo")
    await record_failure(pool, None, ValueError("sem tenant"))  # número desconhecido: nada a registrar
    assert len(pool.rows) == 1
    await record_failure(FakePool(fail=True), "t1", ValueError("x"))  # nunca propaga

    # Transcrição Groq: US$ 0,04/h de áudio, mínimo de 10 s por requisição, modelo desconhecido = 0.
    assert compute_audio_cost_usd("whisper-large-v3-turbo", 3600) == 0.04
    assert compute_audio_cost_usd("whisper-large-v3-turbo", 3) == compute_audio_cost_usd("whisper-large-v3-turbo", 10)
    assert compute_audio_cost_usd("modelo-x", 60) == 0.0
    conn = FakeConn()
    await record_usage(conn, "t1", kind="transcription", model="whisper-large-v3-turbo", audio_seconds=30)
    assert conn.rows and conn.rows[0][1] == "transcription" and conn.rows[0][7] == compute_audio_cost_usd("whisper-large-v3-turbo", 30)

    print("OK — usage recording checks passed")


asyncio.run(main())

