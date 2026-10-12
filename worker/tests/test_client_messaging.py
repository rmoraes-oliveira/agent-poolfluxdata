"""Offline test of the final-client messaging guard, the daily caps and the notifications tool
(fake DB and Redis, no network):
    python worker/tests/test_client_messaging.py
"""

import asyncio
import os
import random
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("APP_URL", "http://localhost")
for key in ("WAHA_BASE_URL", "WAHA_API_KEY", "GROQ_API_KEY", "S3_ENDPOINT_URL",
            "S3_ACCESS_KEY", "S3_SECRET_KEY"):
    os.environ.setdefault(key, "http://x" if key.endswith("URL") else "x")

import client_messaging as cm  # noqa: E402
import outbound  # noqa: E402
import tools.billing as tb  # noqa: E402
from confirmation import process_user_reply  # noqa: E402
from tools.settings import set_client_notifications  # noqa: E402


class FakeRedis:
    """Só o que o código usa: GET/SET/INCR/DECR/EXPIRE, e o EVAL do slot reimplementado em Python."""

    def __init__(self, fail=False):
        self.data, self.fail = {}, fail

    def _check(self):
        if self.fail:
            raise RuntimeError("redis fora")

    async def get(self, k):
        self._check()
        return self.data.get(k)

    async def set(self, k, v, ex=None):
        self._check()
        self.data[k] = v

    async def delete(self, k):
        self._check()
        self.data.pop(k, None)

    async def incr(self, k):
        self._check()
        self.data[k] = int(self.data.get(k, 0)) + 1
        return self.data[k]

    async def decr(self, k):
        self._check()
        self.data[k] = int(self.data.get(k, 0)) - 1
        return self.data[k]

    async def expire(self, k, s):
        self._check()

    async def eval(self, script, numkeys, key, now, gap, max_wait):
        self._check()
        nxt = int(self.data.get(key, 0))
        slot = max(int(now), nxt)
        if int(max_wait) >= 0 and slot - int(now) > int(max_wait):
            return -1
        self.data[key] = slot + int(gap)
        return slot


class FakeConn:
    def __init__(self, notify=False, phone="11988887777"):
        self.notify, self.phone, self.updates = notify, phone, []

    async def fetchval(self, query, *args):
        assert "notify_clients" in query
        return self.notify

    async def fetchrow(self, query, *args):
        assert "from charges c" in query
        return {"payment_link": "https://stripe/x", "amount": 280.0, "name": "Maria Souza", "phone": self.phone}

    async def execute(self, query, *args):
        self.updates.append(args)
        if "update tenants set notify_clients" in query:
            self.notify = args[1]


async def instant(redis, lane, **kw):  # sem dormir de verdade nos testes
    return True


async def main():
    # ── variações de texto ──────────────────────────────────────────────────────
    seen = set()
    for seed in range(40):
        msg = cm.payment_link_message("Maria", 280.0, "https://x/c/1", random.Random(seed))
        assert "Maria" in msg and "R$ 280.00" in msg and "https://x/c/1" in msg
        seen.add(msg)
    assert len(seen) >= 6, f"pouca variação: {len(seen)}"
    assert len({cm.greeting("Ana", random.Random(s)) for s in range(30)}) >= 3

    # ── guarded_client_send ─────────────────────────────────────────────────────
    outbound.pace = instant  # o módulo client_messaging importou `pace` por nome:
    cm.pace = instant
    sent = []

    async def send():
        sent.append(1)

    r = FakeRedis()
    assert await cm.guarded_client_send(r, FakeConn(notify=False), "t1", send) == "disabled" and sent == []
    assert r.data == {}, "desligado não pode gastar teto"
    assert await cm.guarded_client_send(r, FakeConn(notify=True), "t1", send) == "sent" and len(sent) == 1

    # teto do técnico
    outbound.CLIENT_MAX_PER_TENANT_DAY = 2
    outbound.CLIENT_MAX_PER_DAY = 100
    r, sent = FakeRedis(), []
    conn = FakeConn(notify=True)
    got = [await cm.guarded_client_send(r, conn, "t1", send) for _ in range(4)]
    assert got == ["sent", "sent", "limit_tenant", "limit_tenant"], got
    assert await cm.guarded_client_send(r, conn, "t2", send) == "sent", "outro técnico não é afetado"
    day_total = [v for k, v in r.data.items() if k.startswith("wa:client:day:")][0]
    assert day_total == 3, f"o teto global só conta o que saiu: {day_total}"

    # teto global
    outbound.CLIENT_MAX_PER_TENANT_DAY = 100
    outbound.CLIENT_MAX_PER_DAY = 2
    r = FakeRedis()
    got = [await cm.guarded_client_send(r, conn, f"t{i}", send) for i in range(4)]
    assert got == ["sent", "sent", "limit_daily", "limit_daily"], got

    # fila longa demais: não envia e devolve a vaga
    async def busy(redis, lane, **kw):
        return False
    cm.pace = busy
    outbound.CLIENT_MAX_PER_DAY = 100
    r, sent = FakeRedis(), []
    assert await cm.guarded_client_send(r, conn, "t1", send) == "busy" and sent == []
    assert all(v == 0 for k, v in r.data.items() if k.startswith("wa:client:")), r.data
    cm.pace = instant

    # Redis fora do ar: não derruba o atendimento (fail-open), mas segue só com as notificações ligadas
    assert await cm.guarded_client_send(FakeRedis(fail=True), conn, "t1", send) == "sent"
    assert await cm.guarded_client_send(None, conn, "t1", send) == "sent"
    assert await cm.guarded_client_send(None, FakeConn(notify=False), "t1", send) == "disabled"

    # ── ferramenta set_client_notifications ─────────────────────────────────────
    def ctx(conn, redis):
        return SimpleNamespace(dependencies={"conn": conn, "redis": redis, "tenant_id": "t1", "whatsapp_id": "w1"})

    r, conn = FakeRedis(), FakeConn(notify=False)
    assert await set_client_notifications(ctx(conn, r)) == {"notify_clients": False, "changed": False}
    out = await set_client_notifications(ctx(conn, r), enabled=True)
    assert out["awaiting_confirmation"] and "bloqueado" in out["confirmation_message"] and conn.notify is False
    out = await set_client_notifications(ctx(conn, r), enabled=True)  # o modelo não se autoconfirma
    assert out["awaiting_confirmation"] and conn.notify is False
    await process_user_reply(r, "t1", "w1", "sim")
    out = await set_client_notifications(ctx(conn, r), enabled=True)
    assert out == {"notify_clients": True, "changed": True} and conn.notify is True
    assert await set_client_notifications(ctx(conn, r), enabled=True) == {"notify_clients": True, "changed": False}
    out = await set_client_notifications(ctx(conn, r), enabled=False)  # desligar é imediato
    assert out == {"notify_clients": False, "changed": True} and conn.notify is False

    # ── send_payment_link_to_client ─────────────────────────────────────────────
    wa = []

    async def send_message(to, text):
        wa.append((to, text))

    def pctx(conn, redis):
        return SimpleNamespace(dependencies={
            "conn": conn, "redis": redis, "tenant_id": "t1", "whatsapp_id": "w1",
            "send_whatsapp_message": (send_message,)})

    # desligado: devolve o texto para o técnico encaminhar, sem confirmação e sem enviar
    r, conn = FakeRedis(), FakeConn(notify=False)
    out = await tb.send_payment_link_to_client("c1", pctx(conn, r))
    assert out["sent"] is False and out["notifications_off"] and "R$ 280.00" in out["message_to_forward"], out
    assert "/c/c1" in out["message_to_forward"] and wa == [] and r.data == {}

    # ligado: pede confirmação, e só depois do "sim" envia
    conn = FakeConn(notify=True)
    out = await tb.send_payment_link_to_client("c1", pctx(conn, r))
    assert out["awaiting_confirmation"] and wa == [], out
    await process_user_reply(r, "t1", "w1", "sim")
    out = await tb.send_payment_link_to_client("c1", pctx(conn, r))
    assert out == {"sent": True, "client_name": "Maria Souza"} and len(wa) == 1 and wa[0][0] == "5511988887777@c.us"

    # ligado, mas no teto do dia: devolve o texto para encaminhar, não envia
    outbound.CLIENT_MAX_PER_DAY, outbound.CLIENT_MAX_PER_TENANT_DAY = 0, 0
    wa.clear()
    await process_user_reply(r, "t1", "w1", "sim")
    await tb.send_payment_link_to_client("c1", pctx(conn, r))
    await process_user_reply(r, "t1", "w1", "sim")
    out = await tb.send_payment_link_to_client("c1", pctx(conn, r))
    assert out["sent"] is False and out["reason"] in ("limit_daily", "limit_tenant") and "message_to_forward" in out, out
    assert wa == []

    print("OK — client messaging checks passed")


asyncio.run(main())
