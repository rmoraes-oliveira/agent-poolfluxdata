"""Test of the outbound pacing against a REAL Redis (the Lua slot script). Skips if unreachable:
    REDIS_URL=redis://localhost:6379/0 python worker/tests/test_outbound.py
"""

import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import outbound  # noqa: E402
from redis.asyncio import Redis  # noqa: E402


async def main():
    url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    redis = Redis.from_url(url)
    try:
        await redis.ping()
    except Exception as err:  # noqa: BLE001
        print(f"SKIP — Redis indisponível ({err.__class__.__name__})")
        return

    lane = "tech"
    await redis.delete(f"wa:slot:{lane}")
    outbound.GAPS[lane] = (0.30, 0.30)

    # espaçamento: a 2ª e a 3ª mensagem esperam a vez, uma depois da outra
    t0 = time.monotonic()
    for _ in range(3):
        assert await outbound.pace(redis, lane) is True
    elapsed = time.monotonic() - t0
    assert 0.55 <= elapsed < 1.5, f"3 mensagens com intervalo de 0,3 s: {elapsed:.2f}s"

    # fila longa: recusa SEM reservar vaga
    await redis.delete(f"wa:slot:{lane}")
    outbound.GAPS[lane] = (5.0, 5.0)
    assert await outbound.pace(redis, lane, max_wait=1.0) is True   # 1ª: sai já
    before = await redis.get(f"wa:slot:{lane}")
    assert await outbound.pace(redis, lane, max_wait=1.0) is False  # 2ª: esperaria 5 s
    assert await redis.get(f"wa:slot:{lane}") == before, "recusa não pode ocupar a fila"

    # concorrência: 15 chamadas simultâneas recebem vagas distintas e em sequência
    await redis.delete(f"wa:slot:{lane}")
    outbound.GAPS[lane] = (0.05, 0.05)
    t0 = time.monotonic()
    results = await asyncio.gather(*[outbound.pace(redis, lane) for _ in range(15)])
    elapsed = time.monotonic() - t0
    assert all(results) and 0.6 <= elapsed < 2.0, f"15 vagas de 50 ms em sequência: {elapsed:.2f}s"

    # sem Redis ou com Redis quebrado: envia sem ritmo (não derruba o atendimento)
    assert await outbound.pace(None, lane) is True
    assert await outbound.pace(Redis.from_url("redis://127.0.0.1:1/0"), lane) is True

    # tetos diários em Redis de verdade
    day = outbound._day()
    for k in (f"wa:client:day:{day}", f"wa:client:tenant:{day}:tq"):
        await redis.delete(k)
    outbound.CLIENT_MAX_PER_DAY, outbound.CLIENT_MAX_PER_TENANT_DAY = 100, 2
    got = [await outbound.reserve_client_quota(redis, "tq") for _ in range(3)]
    assert got == [None, None, "limit_tenant"], got
    assert int(await redis.get(f"wa:client:day:{day}")) == 2, "o que não coube não conta no global"
    await outbound.refund_client_quota(redis, "tq")
    assert int(await redis.get(f"wa:client:tenant:{day}:tq")) == 1

    for k in (f"wa:slot:{lane}", f"wa:client:day:{day}", f"wa:client:tenant:{day}:tq"):
        await redis.delete(k)
    print("OK — outbound pacing checks passed (real Redis)")


asyncio.run(main())
