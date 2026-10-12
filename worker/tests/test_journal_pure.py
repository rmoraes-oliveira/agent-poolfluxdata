"""Offline test of the change journal helpers and the `journaled` decorator (fake connection, no DB):
    python worker/tests/test_journal_pure.py
"""

import asyncio
import inspect
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from journal import (  # noqa: E402
    WRITE_TOOLS, describe_change, journaled, side_effect_of, summarize_changes,
)


def ch(table, op, before=None, after=None):
    return {"table_name": table, "op": op, "before": before, "after": after, "row_id": "r"}


# ── descrições legíveis ─────────────────────────────────────────────────────────
assert describe_change(ch("clients", "INSERT", after={"name": "Maria Souza"})) == "criou cliente Maria Souza"
assert describe_change(ch("clients", "DELETE", before={"name": "Maria"})) == "apagou cliente Maria"
assert describe_change(ch("clients", "UPDATE", {"name": "Maria", "phone": "1"}, {"name": "Maria", "phone": "2"})) == \
    "alterou cliente Maria (telefone)"
assert describe_change(ch("pools", "INSERT", after={"nickname": "Casa"})) == "criou piscina Casa"
assert describe_change(ch("pools", "INSERT", after={"nickname": None})) == "criou piscina"
assert describe_change(ch("visits", "INSERT", after={"status": "completed", "visit_date": "2026-10-12T15:00:00+00:00"})) == "criou visita de 12/10"
assert describe_change(ch("visits", "UPDATE", {"status": "scheduled", "scheduled_date": "2026-10-15T09:00:00+00:00"},
                          {"status": "cancelled", "scheduled_date": "2026-10-15T09:00:00+00:00"})) == "alterou visita cancelada de 15/10 (situação)"
assert describe_change(ch("charges", "INSERT", after={"amount": 1234.5})) == "criou cobrança de R$ 1.234,50"
# duas colunas com o mesmo rótulo ("situação") aparecem uma vez; colunas ignoradas (created_at) não aparecem
assert describe_change(ch("charges", "UPDATE", {"amount": 280, "status": "pending", "paid_at": None, "payment_method": None, "created_at": "a"},
                          {"amount": 280, "status": "paid", "paid_at": "x", "payment_method": "pix", "created_at": "b"})) == \
    "alterou cobrança de R$ 280,00 (situação, data do pagamento, forma de pagamento)"
assert describe_change(ch("visit_products", "INSERT", after={"quantity": 400})) is None, "detalhe da visita: sem linha própria"

lines = summarize_changes([
    ch("visits", "INSERT", after={"status": "completed", "visit_date": "2026-10-12"}),
    ch("visit_products", "INSERT", after={}), ch("visit_products", "INSERT", after={}),
])
assert lines == ["criou visita de 12/10", "2 produto(s) aplicado(s)"], lines
many = summarize_changes([ch("clients", "INSERT", after={"name": f"C{i}"}) for i in range(7)], limit=3)
assert many[:3] == ["criou cliente C0", "criou cliente C1", "criou cliente C2"] and many[3] == "e mais 4 alteração(ões)", many

# ── efeitos fora do banco ───────────────────────────────────────────────────────
assert side_effect_of("register_visit", {"visit_id": "v", "client_notified": False}) == (None, True)
effect, undoable = side_effect_of("register_visit", {"client_notified": True})
assert "WhatsApp" in effect and undoable is True
effect, undoable = side_effect_of("charge_client", {"charge_id": "c1", "payment_link": "https://x"})
assert "Stripe" in effect and undoable is False, "link criado no Stripe: não desfaz"
assert side_effect_of("charge_client", {"awaiting_confirmation": True}) == (None, True), "só pediu confirmação: nada criado"
assert side_effect_of("charge_client", {"error": "valor inválido"}) == (None, True)
effect, undoable = side_effect_of("mark_charge_paid", {"paid": True})
assert "desativado" in effect and undoable is True
assert side_effect_of("update_client", {"id": "x"}) == (None, True) and side_effect_of("x", "texto") == (None, True)
assert {"register_visit", "charge_client", "mark_charge_paid", "cancel_visit"} <= WRITE_TOOLS
assert not ({"search_client", "list_schedule", "undo_last_action", "check_pending_charges"} & WRITE_TOOLS), "leitura fora do diário"


# ── o decorador ─────────────────────────────────────────────────────────────────
class FakeConn:
    def __init__(self, fail_setup=False):
        self.queries, self.fail_setup = [], fail_setup

    def transaction(self):
        conn = self

        class Tx:
            async def __aenter__(self):
                return None

            async def __aexit__(self, *exc):
                return False

        return Tx()

    async def execute(self, query, *args):
        if self.fail_setup and "insert into agent_actions" in query:
            raise RuntimeError("banco fora")
        self.queries.append((" ".join(query.split()), args))


def ctx(conn):
    return SimpleNamespace(dependencies={"conn": conn, "tenant_id": "t1"})


async def update_client(client_id: str, run_context, phone: str | None = None) -> dict:
    """Atualiza o cliente."""
    return {"id": client_id, "phone": phone}


wrapped = journaled(update_client)
# nome, docstring e assinatura iguais: o schema que o modelo vê não muda
assert wrapped.__name__ == "update_client" and wrapped.__doc__ == "Atualiza o cliente."
assert inspect.signature(wrapped) == inspect.signature(update_client)


async def main():
    conn = FakeConn()
    out = await wrapped("c1", run_context=ctx(conn), phone="11")
    assert out == {"id": "c1", "phone": "11"}
    texts = [q for q, _ in conn.queries]
    assert any("insert into agent_actions" in q for q in texts)
    assert any("set_config('app.action_id', $1, true)" in q for q in texts), "marca a transação"
    assert any("set_config('app.action_id', '', true)" in q for q in texts), "desmarca ao fim"
    assert any("delete from agent_actions" in q and "not exists" in q for q in texts), "descarta ação sem mudança"
    # a ação criada e a limpa usam o mesmo id
    ids = {args[0] for q, args in conn.queries if "insert into agent_actions" in q or "delete from agent_actions" in q}
    assert len(ids) == 1

    # run_context posicional também é reconhecido; sem contexto, passa direto
    assert (await wrapped("c2", ctx(FakeConn())))["id"] == "c2"
    assert (await wrapped("c3", None))["id"] == "c3"

    # o diário NUNCA impede a ferramenta: se o banco falhar ao abrir a ação, a ferramenta roda mesmo assim
    assert (await wrapped("c4", run_context=ctx(FakeConn(fail_setup=True))))["id"] == "c4"

    # exceção da ferramenta propaga igual, e a ação é fechada
    async def boom(run_context):
        raise ValueError("falhou")

    conn = FakeConn()
    try:
        await journaled(boom)(run_context=ctx(conn))
        raise AssertionError("deveria propagar")
    except ValueError as err:
        assert str(err) == "falhou"
    assert any("set_config('app.action_id', '', true)" in q for q, _ in conn.queries), "fecha mesmo com exceção"

    # efeito externo anotado e ação marcada como não desfazível
    async def charge_client(run_context):
        return {"charge_id": "c1", "payment_link": "https://stripe/x"}

    conn = FakeConn()
    await journaled(charge_client)(run_context=ctx(conn))
    updates = [(q, a) for q, a in conn.queries if q.startswith("update agent_actions set side_effects")]
    assert len(updates) == 1 and updates[0][1][2] is False and "Stripe" in updates[0][1][1], updates

    # consulta sem efeito externo: não faz o UPDATE de anotação
    conn = FakeConn()
    await wrapped("c5", run_context=ctx(conn))
    assert not any(q.startswith("update agent_actions") for q, _ in conn.queries)

    print("OK — change journal helpers checks passed")


asyncio.run(main())
