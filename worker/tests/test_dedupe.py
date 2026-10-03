"""Teste do descarte de eventos duplicados do WAHA (precisa de um Redis):
    docker run -d --rm --name pf-dd-redis -p 6391:6379 redis:7-alpine
    REDIS_URL=redis://localhost:6391/0 python worker/tests/test_dedupe.py
"""

import asyncio
import os
import sys

for key in ("WAHA_BASE_URL", "WAHA_API_KEY", "S3_ENDPOINT_URL", "S3_ACCESS_KEY",
            "S3_SECRET_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "REDIS_URL",
            "RABBITMQ_URL", "DATABASE_URL"):
    os.environ.setdefault(key, "http://x" if key.endswith("URL") else "x")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from redis.asyncio import Redis  # noqa: E402

from main import _is_duplicate_event  # noqa: E402


def body(event_id, msg_id):
    return {"raw_event": {"id": event_id, "payload": {"id": msg_id}}}


async def run():
    r = Redis.from_url(os.environ["REDIS_URL"])
    await r.flushdb()

    # mesma mensagem entregue duas vezes -> a segunda é duplicata
    assert await _is_duplicate_event(r, body("evt_1", "false_55@c.us_AAA")) is False
    assert await _is_duplicate_event(r, body("evt_1", "false_55@c.us_AAA")) is True
    # eventos com ids diferentes mas a MESMA mensagem também são duplicata
    assert await _is_duplicate_event(r, body("evt_2", "false_55@c.us_AAA")) is True
    # outra mensagem (mesmo texto, outro id) NÃO é duplicata
    assert await _is_duplicate_event(r, body("evt_3", "false_55@c.us_BBB")) is False
    # sem id de mensagem, cai no id do evento
    assert await _is_duplicate_event(r, {"raw_event": {"id": "evt_9"}}) is False
    assert await _is_duplicate_event(r, {"raw_event": {"id": "evt_9"}}) is True
    # sem nenhum id: não dá para deduplicar, deixa passar
    assert await _is_duplicate_event(r, {"raw_event": {}}) is False
    assert await _is_duplicate_event(r, {"raw_event": {}}) is False
    # concorrência: 20 cópias simultâneas, só uma passa
    results = await asyncio.gather(*[_is_duplicate_event(r, body("e", "msg_conc")) for _ in range(20)])
    assert results.count(False) == 1, results
    assert await r.ttl("seen_event:msg_conc") > 0
    await r.aclose()
    print("OK — dedupe checks passed")


asyncio.run(run())
