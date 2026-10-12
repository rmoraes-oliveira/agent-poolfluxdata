"""Offline test of the manual "mark charge as paid" tool (fake DB/Redis, no network):
    python worker/tests/test_mark_charge_paid.py
"""

import asyncio
import os
import sys
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("APP_URL", "http://localhost")
for key in ("WAHA_BASE_URL", "WAHA_API_KEY", "GROQ_API_KEY", "S3_ENDPOINT_URL",
            "S3_ACCESS_KEY", "S3_SECRET_KEY"):
    os.environ.setdefault(key, "http://x" if key.endswith("URL") else "x")

import tools.billing as tb  # noqa: E402
from billing import normalize_payment_method  # noqa: E402
from confirmation import process_user_reply  # noqa: E402


class FakeRedis:
    def __init__(self):
        self.data = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, ex=None):
        self.data[key] = value

    async def delete(self, key):
        self.data.pop(key, None)


def charge(cid="c1", amount="280", status="overdue", client="Maria Souza"):
    return {"id": cid, "amount": Decimal(amount), "due_date": date(2026, 9, 30),
            "status": status, "client": client}


class FakeConn:
    def __init__(self, rows, update_result="__default__"):
        self.rows = rows
        self.updates = []
        self.update_result = (
            {"stripe_checkout_session_id": "cs_test_123"}
            if update_result == "__default__" else update_result
        )

    async def fetch(self, query, *args):
        return self.rows

    async def fetchrow(self, query, *args):
        assert "update charges" in query
        self.updates.append(args)
        return self.update_result


def ctx(conn, redis):
    return SimpleNamespace(dependencies={
        "conn": conn, "redis": redis, "tenant_id": "t1", "whatsapp_id": "w1"})


async def main():
    expired = []

    async def fake_expire(session_id):
        expired.append(session_id)
        return True

    tb.expire_payment_link = fake_expire

    # formas de pagamento: sinônimos e acento; "stripe" não pode ser informado
    for raw, want in [("Pix", "pix"), ("PIX", "pix"), ("em dinheiro", None), ("dinheiro", "dinheiro"),
                      ("espécie", "dinheiro"), ("TED", "transferencia"), ("transferência", "transferencia"),
                      ("débito", "cartao"), ("stripe", None), ("", None), (None, None)]:
        assert normalize_payment_method(raw) == want, (raw, normalize_payment_method(raw), want)

    # forma inválida: erro, nada consultado
    r = FakeRedis()
    out = await tb.mark_charge_paid("Maria", "stripe", ctx(FakeConn([charge()]), r))
    assert "error" in out and r.data == {}

    # sem cobrança em aberto
    out = await tb.mark_charge_paid("Maria", "pix", ctx(FakeConn([]), FakeRedis()))
    assert "error" in out and "em aberto" in out["error"]

    # mais de uma: lista para o técnico escolher, sem pedir confirmação ainda
    r = FakeRedis()
    out = await tb.mark_charge_paid(
        "Maria", "pix", ctx(FakeConn([charge("c1"), charge("c2", "300")]), r))
    assert "error" in out and len(out["charges"]) == 2 and r.data == {}

    # uma só: 1ª chamada só pede confirmação e NÃO atualiza
    r = FakeRedis()
    conn = FakeConn([charge()])
    out = await tb.mark_charge_paid("Maria", "Pix", ctx(conn, r))
    assert out["awaiting_confirmation"] and "R$ 280.00" in out["confirmation_message"]
    assert "pix" in out["confirmation_message"] and conn.updates == [] and expired == []

    # o modelo não consegue se autoconfirmar na mesma execução
    out = await tb.mark_charge_paid("Maria", "Pix", ctx(conn, r))
    assert out["awaiting_confirmation"] and conn.updates == []

    # "sim" -> mesma chamada executa: baixa com a forma e expira o link
    await process_user_reply(r, "t1", "w1", "sim")
    out = await tb.mark_charge_paid("Maria", "Pix", ctx(conn, r))
    assert out["paid"] and out["payment_method"] == "pix" and out["payment_link_disabled"]
    assert conn.updates == [("c1", "pix")] and expired == ["cs_test_123"]

    # consumida: precisa confirmar de novo
    out = await tb.mark_charge_paid("Maria", "Pix", ctx(conn, r))
    assert out["awaiting_confirmation"]

    # "sim" para pix NÃO vale para dinheiro (fingerprint inclui a forma)
    r = FakeRedis()
    conn = FakeConn([charge()])
    await tb.mark_charge_paid("Maria", "pix", ctx(conn, r))
    await process_user_reply(r, "t1", "w1", "sim")
    out = await tb.mark_charge_paid("Maria", "dinheiro", ctx(conn, r))
    assert out["awaiting_confirmation"] and conn.updates == []

    # outra mensagem que não seja "sim" descarta a ação pendente
    r = FakeRedis()
    conn = FakeConn([charge()])
    await tb.mark_charge_paid("Maria", "pix", ctx(conn, r))
    await process_user_reply(r, "t1", "w1", "na verdade foi em dinheiro")
    await process_user_reply(r, "t1", "w1", "sim")
    out = await tb.mark_charge_paid("Maria", "pix", ctx(conn, r))
    assert out["awaiting_confirmation"] and conn.updates == []

    # o webhook baixou no meio tempo: update não acha linha em aberto
    expired.clear()
    r = FakeRedis()
    conn = FakeConn([charge()], update_result=None)
    await tb.mark_charge_paid("Maria", "pix", ctx(conn, r))
    await process_user_reply(r, "t1", "w1", "sim")
    out = await tb.mark_charge_paid("Maria", "pix", ctx(conn, r))
    assert "error" in out and "já foi baixada" in out["error"] and expired == []

    print("OK — mark_charge_paid checks passed")


asyncio.run(main())
