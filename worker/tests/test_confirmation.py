"""Offline test of the code-enforced confirmation and charge-amount bounds
(fake Redis, no DB, no network):
    python worker/tests/test_confirmation.py
"""

import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("APP_URL", "http://localhost")

from billing import validate_charge_amount  # noqa: E402
from confirmation import is_affirmative, process_user_reply, require_confirmation  # noqa: E402


class FakeRedis:
    def __init__(self):
        self.data = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, ex=None):
        self.data[key] = value

    async def delete(self, key):
        self.data.pop(key, None)


def ctx(redis):
    return SimpleNamespace(
        dependencies={"redis": redis, "tenant_id": "t1", "whatsapp_id": "w1"}
    )


async def main():
    for yes in ["sim", "Sim!", "pode gerar", "confirmo", "👍", "isso mesmo", "com certeza", "ok"]:
        assert is_affirmative(yes), yes
    for no in ["não", "nao pode", "sim, mas vence dia 15", "gera de 200", "", "sim sim sim sim sim sim"]:
        assert not is_affirmative(no), no

    args = ("charge_client", {"client_id": "c1", "amount": 150.0}, "Gerar R$ 150,00 para Maria.")

    # first call never executes, and the LLM can't self-confirm in the same run
    r = FakeRedis()
    first = await require_confirmation(ctx(r), *args)
    assert first["awaiting_confirmation"] and "Confirma?" in first["confirmation_message"]
    assert (await require_confirmation(ctx(r), *args))["awaiting_confirmation"]

    # next message "sim" -> same call executes once, then needs confirmation again
    await process_user_reply(r, "t1", "w1", "sim")
    assert await require_confirmation(ctx(r), *args) is None
    assert (await require_confirmation(ctx(r), *args))["awaiting_confirmation"]

    # different arguments after a yes -> not executed
    await process_user_reply(r, "t1", "w1", "sim")
    other = ("charge_client", {"client_id": "c1", "amount": 1500.0}, "x")
    assert (await require_confirmation(ctx(r), *other))["awaiting_confirmation"]

    # "no" / other text discards the pending action
    r = FakeRedis()
    await require_confirmation(ctx(r), *args)
    await process_user_reply(r, "t1", "w1", "não, são 200")
    assert r.data == {}
    await process_user_reply(r, "t1", "w1", "sim")
    assert (await require_confirmation(ctx(r), *args))["awaiting_confirmation"]

    # a confirmation the LLM didn't use expires at the next message
    r = FakeRedis()
    await require_confirmation(ctx(r), *args)
    await process_user_reply(r, "t1", "w1", "sim")
    await process_user_reply(r, "t1", "w1", "ok")
    assert (await require_confirmation(ctx(r), *args))["awaiting_confirmation"]

    # another conversation's yes doesn't confirm this one
    r = FakeRedis()
    await require_confirmation(ctx(r), *args)
    await process_user_reply(r, "t1", "w2", "sim")
    assert (await require_confirmation(ctx(r), *args))["awaiting_confirmation"]

    # amount bounds
    assert validate_charge_amount(150) == (150.0, None)
    for bad in [0, -10, 0.5, 150000, float("nan"), float("inf"), "abc", None]:
        assert validate_charge_amount(bad)[1], bad

    print("OK — confirmation and amount checks passed")


asyncio.run(main())
