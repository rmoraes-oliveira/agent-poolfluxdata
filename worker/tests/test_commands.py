"""Offline test of the no-LLM command router (fake connection, no DB, no network):
    python worker/tests/test_commands.py
"""

import asyncio
import os
import sys
from datetime import date, datetime, timezone
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("APP_URL", "http://localhost")
for key in ("WAHA_BASE_URL", "WAHA_API_KEY", "GROQ_API_KEY", "S3_ENDPOINT_URL",
            "S3_ACCESS_KEY", "S3_SECRET_KEY"):
    os.environ.setdefault(key, "http://x" if key.endswith("URL") else "x")

from commands import try_command  # noqa: E402


class FakeConn:
    """Devolve linhas fixas e guarda as queries/argumentos para conferência."""

    def __init__(self):
        self.calls = []

    async def fetch(self, query, *args):
        self.calls.append((" ".join(query.split()), args))
        q = query.lower()
        if "from visits v" in q and "status = 'scheduled'" in q:
            return [{"visit_id": "1", "pool": "Casa", "client": "Maria Souza",
                     "address": "Rua A, 10",
                     "scheduled_date": datetime(2026, 10, 14, 12, tzinfo=timezone.utc)}]
        if "from charges" in q:
            return [{"id": "c1", "amount": Decimal("1234.5"), "status": "overdue",
                     "due_date": date(2026, 10, 1), "client": "João"}]
        if "from clients" in q and "active order by name" in q:
            return [{"name": "Ana", "phone": "5511999990000"}]
        if "from clients" in q:
            return [{"id": "x", "name": "Maria Souza", "phone": "5511988887777",
                     "address": "Rua A, 10", "billing_day": 5, "active": True}]
        if "from pools" in q:
            return [{"pool_id": "p", "nickname": "Casa", "volume_liters": 30000,
                     "monthly_fee": Decimal("280"), "active": True,
                     "client": "Maria Souza", "billing_day": 5}]
        if "status = 'completed'" in q:
            return [{"visit_id": "v", "visit_date": datetime(2026, 10, 9, 15, tzinfo=timezone.utc),
                     "checklist": {}, "notes": None, "pool": "Casa", "client": "Maria Souza"}]
        return []


# mensagem -> trecho esperado na resposta (None = deve seguir para o LLM)
CASES = [
    ("menu", "Atalhos"),
    ("Ajuda!", "Atalhos"),
    ("agenda", "Agenda"),
    ("Agenda 3 dias", "próximos 3 dia"),
    ("agenda 3", "próximos 3 dia"),
    ("agenda semana", "próximos 7 dia"),
    ("quais são as próximas visitas?", "Agenda"),
    ("quais são minhas próximas visitas?", "Agenda"),
    ("pendentes", "R$ 1.234,50"),
    ("cobranças pendentes", "atrasada"),
    ("pendentes da Maria", "Cobranças pendentes de Maria"),
    ("pendentes do João", "de João"),
    ("pendentes da Maria Souza Lima", "de Maria Souza Lima"),
    ("clientes", "Clientes ativos"),
    ("quem são os meus clientes?", "Clientes ativos"),
    ("cliente Maria", "Rua A, 10"),
    ("piscinas da Maria", "30.000 L"),
    ("visitas", "Últimas visitas"),
    ("últimas visitas", "Últimas visitas"),
    ("visitas da Maria", "Últimas visitas de Maria"),
    # texto livre / escrita / continuações: tem que ir para o agente
    ("piscina da maria souza de 30 mil litros", None),
    ("cliente novo João Silva 11999990000", None),
    ("novo cliente Pedro", None),
    ("registra visita do joão, ph 7.2, cloro 1.5", None),
    ("quais visitas tenho agendadas nos próximos 3 dias?", None),
    ("quais cobranças pendentes eu tenho", None),
    ("pendentes Maria", None),
    ("visitas Maria", None),
    ("visitas da semana passada que fiz", None),
    ("cliente que mais deve este mês e não pagou nada", None),
    ("visitas hoje", None),
    ("visitas da semana", None),
    ("pendentes hoje", None),
    ("o que tenho na agenda amanhã de manhã?", None),
    ("quero cobrar a Maria 150 reais", None),
    ("sim", None),
    ("4", None),
    ("valor de 280, todo dia primeiro", None),
    ("oi", None),
    ("", None),
]


async def main():
    failures = 0
    for text, expected in CASES:
        conn = FakeConn()
        reply = await try_command(conn, text)
        if expected is None:
            ok = reply is None and not conn.calls
        else:
            ok = reply is not None and expected in reply
        if not ok:
            failures += 1
            print(f"FALHOU: {text!r} -> esperado {expected!r}, veio {reply!r}")

    # comando "ficha": usa a consulta e o texto da ficha (determinísticos), sem modelo
    import commands as _cmd
    from datetime import datetime, timezone

    fake = {"client": {"id": "c", "name": "Maria Souza", "phone": None, "address": None, "notes": None, "billing_day": None, "active": True},
            "pools": [], "visits": [{"visit_date": datetime(2026, 10, 9, 15, tzinfo=timezone.utc), "checklist": {"ph": 7.2}, "notes": None, "nickname": None}],
            "next_visit": None, "charges": []}
    seen = {}

    async def fake_resolve(conn, client_id, client_name):
        seen["name"] = client_name
        if client_name == "joao":
            return None, {"error": "mais de um", "candidates": [{"client_id": "1", "name": "João Silva"}, {"client_id": "2", "name": "João Souza"}]}
        if client_name.lower() == "zzz":
            return None, {"error": "nenhum cliente"}
        return "c", None

    async def fake_fetch(conn, client_id):
        return fake

    _cmd.resolve_client_id, _cmd.fetch_ficha = fake_resolve, fake_fetch
    for text in ("ficha da Maria", "Ficha Maria Souza", "resumo do cliente Maria", "ficha do cliente Maria"):
        out = await try_command(FakeConn(), text)
        assert out and "👤 *Maria Souza*" in out and "pH 7,2" in out, (text, out)
    assert (await try_command(FakeConn(), "ficha do João"))  # nome com acento chega ao resolvedor com o acento
    assert seen["name"] == "João"
    assert "João Silva, João Souza" in await try_command(FakeConn(), "ficha joao")
    assert "Não encontrei" in await try_command(FakeConn(), "ficha da Zzz")
    # frases que NÃO são o comando seguem para o agente (resumo do dia, período, frase solta)
    for text in ("resumo do dia", "resumo da semana", "ficha", "resumo", "me dá a ficha técnica completa de todos os meus clientes ativos agora"):
        assert await try_command(FakeConn(), text) is None, text

    # agenda limita o intervalo (agenda 99 -> 30 dias)
    conn = FakeConn()
    reply = await try_command(conn, "agenda 99 dias")
    if "próximos 30 dia" not in (reply or ""):
        failures += 1
        print(f"FALHOU: agenda 99 dias não foi limitada: {reply!r}")

    # o nome vai como parâmetro da query (nunca concatenado no SQL)
    conn = FakeConn()
    await try_command(conn, "cliente maria'; drop table clients;--")
    sql, args = conn.calls[0]
    if "drop" in sql or not any("drop" in str(a) for a in args):
        failures += 1
        print(f"FALHOU: nome não foi parametrizado: {sql!r} {args!r}")

    # o nome chega ao banco com acento e caixa originais (ilike não ignora acento)
    for text, expected_arg in (("cliente João", "%João%"), ("Piscinas da JOSÉ Antônio", "%JOSÉ Antônio%"),
                               ("pendentes de Conceição!", "%Conceição%")):
        conn = FakeConn()
        await try_command(conn, text)
        args = conn.calls[0][1] if conn.calls else ()
        if expected_arg not in args:
            failures += 1
            print(f"FALHOU: {text!r} -> args {args!r}, esperado {expected_arg!r}")

    # piscina sem apelido não vira "(None)"
    class NoNick(FakeConn):
        async def fetch(self, query, *args):
            rows = await super().fetch(query, *args)
            return [{**r, "pool": None} if "pool" in r else r for r in rows]

    reply = await try_command(NoNick(), "agenda")
    if "None" in (reply or "None"):
        failures += 1
        print(f"FALHOU: apelido None apareceu na agenda: {reply!r}")

    total = len(CASES) + 6
    print(f"{total - failures}/{total} ok")
    sys.exit(1 if failures else 0)


asyncio.run(main())
