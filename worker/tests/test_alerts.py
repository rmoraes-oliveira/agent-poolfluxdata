"""Teste offline do alerta por Telegram: formato da chamada e que o token não vaza no log.
    python worker/tests/test_alerts.py
"""

import asyncio
import contextlib
import io
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["TELEGRAM_BOT_TOKEN"] = "123:SEGREDO"
os.environ["TELEGRAM_CHAT_ID"] = "42"

sys.modules.setdefault("waha_client", types.SimpleNamespace(send_whatsapp_message=None))
import alerts  # noqa: E402


class FakeConn:
    async def fetchval(self, *a):
        return "k"


class FakePool:
    def acquire(self):
        pool = self

        class Ctx:
            async def __aenter__(self_):
                return FakeConn()

            async def __aexit__(self_, *a):
                return False

        return Ctx()


calls = []


class FakeResp:
    def __init__(self, fail):
        self.fail = fail

    def raise_for_status(self):
        if self.fail:
            raise RuntimeError("falhou em https://api.telegram.org/bot123:SEGREDO/sendMessage")


def fake_client(fail):
    class C:
        def __init__(self, **kw): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

        async def post(self, url, json=None):
            calls.append((url, json))
            return FakeResp(fail)

    return C


async def main():
    alerts.httpx.AsyncClient = fake_client(False)
    assert await alerts.send_ops_alert(FakePool(), "k", "oi")
    assert calls == [("https://api.telegram.org/bot123:SEGREDO/sendMessage", {"chat_id": "42", "text": "oi"})], calls

    alerts.httpx.AsyncClient = fake_client(True)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert await alerts.send_ops_alert(FakePool(), "k", "oi")  # falha no Telegram não propaga
    assert "SEGREDO" not in out.getvalue().replace("ALERTA operacional [k]: oi", ""), out.getvalue()
    assert "falha no Telegram" in out.getvalue()
    print("ok")


asyncio.run(main())
