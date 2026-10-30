"""Testes do envio de prospecção, sem rede (WAHA falso via httpx.MockTransport).

  uv run python tests/test_outreach.py                         # só as partes puras
  OUTREACH_TEST_DATABASE_URL=postgresql://.../outreach_test \
      uv run python tests/test_outreach.py                     # + fluxo completo contra um banco de TESTE

A parte com banco exige que o nome do banco contenha "test" (nunca roda contra o banco de produção) e
apaga as tabelas prospects/outreach_* dele.
"""

import asyncio
import os
import random
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from outreach import messages, schedule  # noqa: E402
from outreach.config import Config  # noqa: E402
from outreach.guard import kill_switch_reason  # noqa: E402

from outreach.config import _default_messages_file  # noqa: E402

DATA = messages.load_messages(_default_messages_file())
TZ = ZoneInfo("America/Sao_Paulo")
CFG = Config()


# ── mensagens ─────────────────────────────────────────────────────────────────────
def test_messages() -> None:
    assert messages.first_name("Marcia Bruna De Oliveira Neri") == "Marcia"
    assert messages.first_name("Paraiso Das Aguas") is None          # empresa
    assert messages.first_name("Possati Piscinas | Piscineiro") is None
    assert messages.first_name("Aquamarine") is None                  # uma palavra só: ambíguo
    assert messages.first_name("Rodrigo") is None
    assert messages.first_name(None) is None

    rng, state, prev_vid, prev_opening = random.Random(3), {}, None, None
    for i in range(400):
        name = "Ana Maria Silva" if i % 2 else "Casa da Piscina Ltda"
        text, vid, state = messages.build_first_contact(DATA, name, rng, state)
        assert vid != prev_vid, "combinação repetida em seguida"
        assert state["opening"] != prev_opening, "abertura repetida em seguida"
        prev_vid, prev_opening = vid, state["opening"]
        assert "{" not in text and "}" not in text
        parts = text.split("\n\n")
        assert len(parts) == 3, repr(text)                      # parágrafo, oferta, saída
        assert "\n" not in parts[1] and "*quero testar*" in parts[1] and "http" not in text   # sem link no primeiro contato
        assert "R$" not in text                                   # sem preço no primeiro contato
        if i % 2 == 0:
            assert "Ana" not in text                              # empresa: abertura sem nome

    # o primeiro nome só aparece quando é pessoa
    text, _, _ = messages.build_first_contact(DATA, "Ana Maria Silva", random.Random(1), {})
    assert "Ana" in text

    # follow-up em rodízio, com a estrutura preservada para pessoa e para empresa
    state, seen = {}, []
    for name in ("Ana Maria Silva", "Loja X", "Ana Maria Silva", "Loja X"):
        text, fid, state = messages.build_followup(DATA, name, state)
        seen.append(fid)
        assert "{" not in text and "\n\n" in text and "*quero testar*" in text and "http" not in text
    assert seen == ["F1", "F2", "F3", "F1"]


# ── janela, calendário, aquecimento ────────────────────────────────────────────────
def test_schedule() -> None:
    assert schedule.easter(2026) == date(2026, 4, 5)
    assert date(2026, 4, 3) in schedule.holidays(2026)            # sexta-feira santa
    assert date(2026, 11, 2) in schedule.holidays(2026)
    at = lambda d, h, m=0: datetime(d.year, d.month, d.day, h, m, tzinfo=TZ)  # noqa: E731
    tue = date(2026, 10, 20)
    assert schedule.in_window(at(tue, 9), CFG) and schedule.in_window(at(tue, 17, 59), CFG)
    assert not schedule.in_window(at(tue, 8, 59), CFG) and not schedule.in_window(at(tue, 18), CFG)
    assert not schedule.in_window(at(date(2026, 10, 24), 10), CFG)      # sábado
    assert not schedule.in_window(at(date(2026, 11, 2), 10), CFG)       # feriado (segunda)
    assert not schedule.in_window(at(date(2026, 4, 3), 10), CFG)        # sexta-feira santa
    assert schedule.next_window_start(at(date(2026, 10, 23), 19), CFG) == at(date(2026, 10, 26), 9)
    assert schedule.next_window_start(at(tue, 7), CFG) == at(tue, 9)
    assert schedule.next_window_start(at(date(2026, 10, 30), 19), CFG) == at(date(2026, 11, 3), 9)  # pula o feriado
    assert schedule.add_business_days(date(2026, 10, 29), 4) == date(2026, 11, 5)
    assert [schedule.warmup_cap(d, CFG, False) for d in (1, 2, 3, 4, 10)] == [10, 20, 40, 40, 40]
    assert schedule.warmup_cap(1, CFG, True) == 40                   # só com a flag explícita
    # padrões de produção (proposta inicial, conservadora): lote 5, teto 40/dia, kill switch mais sensível
    assert CFG.batch_size == 5 and CFG.batch_gap_minutes == (25, 30) and CFG.message_gap_seconds == (20, 90)
    assert CFG.daily_max == 40 and CFG.min_delivery == 0.7 and CFG.optout_max_24h == 3


# ── kill switch ────────────────────────────────────────────────────────────────────
def test_guard() -> None:
    ok = lambda **k: {"result": "sent", "acked": True, "optout": False, "age_hours": 1.0, **k}  # noqa: E731
    assert kill_switch_reason(CFG, [ok() for _ in range(20)]) is None
    assert kill_switch_reason(CFG, [ok(result="erro", acked=None)] * 3 + [ok()]) == "3 erros de envio seguidos"
    assert kill_switch_reason(CFG, [ok(result="erro", acked=None)] * 2 + [ok()]) is None
    # número sem WhatsApp não conta como erro de envio
    assert kill_switch_reason(CFG, [ok(result="sem_whatsapp", acked=None)] * 5) is None
    low = [ok(acked=False) for _ in range(8)] + [ok(acked=True) for _ in range(4)]       # 33% entregues
    assert "entrega caiu" in kill_switch_reason(CFG, low)
    assert kill_switch_reason(CFG, [ok(acked=False) for _ in range(5)]) is None              # amostra pequena
    assert kill_switch_reason(CFG, [ok(acked=None, age_hours=0.05) for _ in range(30)]) is None  # ainda sem confirmação
    assert "pedidos para sair" in kill_switch_reason(CFG, [ok(optout=True) for _ in range(5)] + [ok() for _ in range(40)])
    ratio = [ok(optout=True) for _ in range(4)] + [ok() for _ in range(8)]                 # 4 de 12 = 33%
    assert "pedidos para sair" in kill_switch_reason(CFG, ratio)                           # 4 em 24 h (limite 3)
    assert "pediram para sair" in kill_switch_reason(Config(optout_max_24h=99), ratio)   # só pela proporção
    assert kill_switch_reason(CFG, [ok(optout=True, age_hours=30)] * 10 + [ok()] * 3) is None  # fora das 24 h


# ── fluxo completo contra um banco de TESTE ────────────────────────────────────────
class FakeWaha:
    """Servidor WAHA falso. `no_whatsapp`: números que não existem; `fail_send`: envios que falham."""

    def __init__(self) -> None:
        self.no_whatsapp: set[str] = set()
        self.fail_send = False
        self.sent: list[tuple[str, str]] = []
        self.typing: list[tuple[str, bool]] = []
        self.checked: list[str] = []
        self.session = "WORKING"

    def handler(self, request: httpx.Request) -> httpx.Response:
        import json

        path = request.url.path
        if path == "/api/sessions/default":
            return httpx.Response(200, json={"name": "default", "status": self.session})
        if path == "/api/contacts/check-exists":
            phone = request.url.params["phone"]
            self.checked.append(phone)
            exists = phone not in self.no_whatsapp
            return httpx.Response(200, json={"numberExists": exists, "chatId": f"{phone}@c.us" if exists else None})
        body = json.loads(request.content or b"{}")
        if path in ("/api/startTyping", "/api/stopTyping"):
            self.typing.append((body["chatId"], path.endswith("startTyping")))
            return httpx.Response(201, json={})
        if path == "/api/sendText":
            if self.fail_send:
                return httpx.Response(500, json={"error": "boom"})
            self.sent.append((body["chatId"], body["text"]))
            return httpx.Response(201, json={"id": f"true_{body['chatId']}_MSG{len(self.sent):04d}"})
        return httpx.Response(404)


async def db_flow(url: str) -> None:
    import asyncpg

    from outreach import db
    from outreach.service import Outreach
    from outreach.wahaclient import Waha

    dbname = url.rsplit("/", 1)[-1].split("?")[0]
    assert "test" in dbname, f"recuso rodar contra o banco {dbname!r}: o nome precisa conter 'test'"
    pool = await asyncpg.create_pool(url, min_size=1, max_size=4)
    # a cadência é testada com lote 10 e teto 150; os padrões de produção (5 e 40) têm teste próprio acima
    cfg = Config(waha_key="k", batch_size=10, daily_max=150)

    async def reset() -> None:
        async with pool.acquire() as c:
            await c.execute("truncate outreach_log, outreach_queue, outreach_control, prospects, tenant_phones, tenants, wa_outbound cascade")
            await db.get_control(c)

    wid = lambda i: f"55119{i:08d}@c.us"  # noqa: E731

    async def seed(n: int, start: int = 1, queue: str = "alta") -> list[str]:
        ids = [wid(i) for i in range(start, start + n)]
        async with pool.acquire() as c:
            for i, w in enumerate(ids):
                await c.execute("insert into prospects (whatsapp_id, nome, origem) values ($1, $2, 'cnpj')", w, f"Empresa {i} Piscinas")
                await c.execute(
                    "insert into outreach_queue (whatsapp_id, queue, cidade, cidade_norm, uf) values ($1, $2, 'São Paulo', 'sao paulo', 'SP')", w, queue
                )
        return ids

    def build(fake: FakeWaha, clock_box: list, sleeps: list) -> Outreach:
        waha = Waha(cfg, transport=httpx.MockTransport(fake.handler))

        async def sleep(s: float) -> None:
            sleeps.append(s)

        async def notify(text: str) -> None:
            sleeps.append(("notify", text))

        return Outreach(cfg, pool, waha, DATA, rng=random.Random(5), clock=lambda: clock_box[0], sleep=sleep, notify=notify)

    # relógio falso: 09:05 do próximo dia útil (os contadores do banco usam a data real; a janela, este relógio)
    start = schedule.next_window_start(datetime.now(TZ) + timedelta(days=1), cfg) + timedelta(minutes=5)

    async def status_of(w: str) -> str:
        async with pool.acquire() as c:
            return await c.fetchval("select status from outreach_queue where whatsapp_id = $1", w)

    # 1) bloqueios: técnico, pediu para sair, respondeu, fora de prospects/fila, e idempotência
    await reset()
    ids = await seed(8)
    async with pool.acquire() as c:
        t = await c.fetchval("insert into tenants (nome) values ('Tec') returning id")
        await c.execute("insert into tenant_phones (tenant_id, whatsapp_id) values ($1, $2)", t, ids[0])
        await c.execute("update prospects set opted_out_at = now() where whatsapp_id = $1", ids[1])
        await c.execute("update prospects set replied_at = now() where whatsapp_id = $1", ids[2])
        await c.execute("update prospects set handled = true where whatsapp_id = $1", ids[3])
        await c.execute("update prospects set contacted_at = now() where whatsapp_id = $1", ids[4])
        assert "fora_de_prospects" in await db.blocking_reasons(c, wid(999), "primeiro")
        assert set(await db.blocking_reasons(c, ids[0], "primeiro")) == {"ja_e_tecnico"}
        assert "ja_contatado" in await db.blocking_reasons(c, ids[4], "primeiro")
        await c.execute("insert into prospects (whatsapp_id) values ($1)", wid(998))
        assert await db.blocking_reasons(c, wid(998), "primeiro") == ["fora_da_fila"]
    fake, clock, sleeps = FakeWaha(), [start], []
    svc = build(fake, clock, sleeps)
    async with pool.acquire() as c:
        await db.set_control(c, running=True, send_enabled=True, filters={"queue": "alta"}, guard_since=start - timedelta(days=3))
    sent, stop = await svc.run_batch(10, {"queue": "alta"})
    sent_to = {chat for chat, _ in fake.sent}
    assert sent_to == {ids[5], ids[6], ids[7]}, sent_to                      # só os 3 elegíveis, ids[4] já contatado
    assert stop == "fila_vazia" and sent == 3
    # direto no send_one: número fora de prospects é recusado, sem nenhuma chamada ao WAHA
    before = len(fake.sent)
    res = await svc.send_one({"whatsapp_id": wid(999), "nome": "X", "kind": "primeiro"})
    assert res == "bloqueado" and len(fake.sent) == before
    res = await svc.send_one({"whatsapp_id": ids[0], "nome": "X", "kind": "primeiro"})   # é técnico
    assert res == "bloqueado" and len(fake.sent) == before
    # idempotência: rodar de novo não reenvia
    sent, stop = await svc.run_batch(10, {"queue": "alta"})
    assert sent == 0 and len(fake.sent) == before
    assert await status_of(ids[5]) == "enviado"
    async with pool.acquire() as c:
        assert await c.fetchval("select contacted_at is not null from prospects where whatsapp_id = $1", ids[5])
    # digitação antes do envio e intervalos entre mensagens dentro de 20–90 s
    assert {chat for chat, on in fake.typing if on} == sent_to and {chat for chat, on in fake.typing if not on} == sent_to
    gaps = [s for s in sleeps if isinstance(s, float) and 15 <= s <= 90]
    assert len(gaps) >= 2 and all(20 <= g <= 90 for g in gaps[:2]), gaps

    # 2) sem WhatsApp: não envia, marca erro; envio que falha não é refeito
    await reset()
    ids = await seed(3)
    fake, clock, sleeps = FakeWaha(), [start], []
    fake.no_whatsapp = {ids[0].split("@")[0]}
    svc = build(fake, clock, sleeps)
    async with pool.acquire() as c:
        await db.set_control(c, running=True, filters={"queue": "alta"}, guard_since=start - timedelta(days=3))
    await svc.run_batch(10, {"queue": "alta"})
    assert ids[0] not in {chat for chat, _ in fake.sent} and await status_of(ids[0]) == "erro"
    await reset()
    ids = await seed(2)
    fake, clock, sleeps = FakeWaha(), [start], []
    fake.fail_send = True
    svc = build(fake, clock, sleeps)
    async with pool.acquire() as c:
        await db.set_control(c, running=True, filters={"queue": "alta"}, guard_since=start - timedelta(days=3))
    sent, _ = await svc.run_batch(10, {"queue": "alta"})
    assert sent == 0 and [await status_of(i) for i in ids] == ["erro", "erro"]
    fake.fail_send = False
    sent, _ = await svc.run_batch(10, {"queue": "alta"})
    assert sent == 0 and not fake.sent                                       # erro não é reenviado sozinho

    # 3) kill switch: 3 erros seguidos pausam o envio e o motivo é avisado
    await reset()
    await seed(20)
    fake, clock, sleeps = FakeWaha(), [start], []
    fake.fail_send = True
    svc = build(fake, clock, sleeps)
    async with pool.acquire() as c:
        await db.set_control(c, running=True, send_enabled=True, filters={"queue": "alta"}, guard_since=start - timedelta(days=3))
    sent, stop = await svc.run_batch(10, {"queue": "alta"})
    assert stop == "kill_switch" and sent == 0
    async with pool.acquire() as c:
        ctrl = await db.get_control(c)
        errors = await c.fetchval("select count(*) from outreach_log where result = 'erro'")
    assert not ctrl["running"] and "3 erros de envio seguidos" in ctrl["paused_reason"] and errors == 3
    assert any(isinstance(s, tuple) and "kill switch" in s[1] for s in sleeps)
    fake.fail_send = False
    assert await svc.tick() == cfg.poll_seconds and not fake.sent             # parado: não envia mais nada

    # 4) cadência e aquecimento (tick): dia 1 = teto 10, lote de 10, pausa de 25–30 min entre lotes
    await reset()
    await seed(60)
    fake, clock, sleeps = FakeWaha(), [start], []
    svc = build(fake, clock, sleeps)
    async with pool.acquire() as c:
        await db.set_control(c, running=True, send_enabled=True, filters={"queue": "alta"}, guard_since=start - timedelta(days=3))
    await svc.tick()
    assert len(fake.sent) == 10
    async with pool.acquire() as c:
        ctrl = await db.get_control(c)
    gap = (ctrl["next_batch_at"] - start).total_seconds() / 60
    assert 25 <= gap <= 30.01, gap
    clock[0] = start + timedelta(minutes=31)
    await svc.tick()
    assert len(fake.sent) == 10, "dia 1 não pode passar de 10 (aquecimento)"
    async with pool.acquire() as c:        # sem aquecimento (flag explícita): segue até o teto de segurança
        await db.set_control(c, no_warmup=True)
    await svc.tick()
    assert len(fake.sent) == 20

    # 5) fora da janela não envia
    await reset()
    await seed(5)
    fake, clock, sleeps = FakeWaha(), [datetime(2026, 10, 24, 11, tzinfo=TZ)], []      # sábado
    svc = build(fake, clock, sleeps)
    async with pool.acquire() as c:
        await db.set_control(c, running=True, send_enabled=True, filters={"queue": "alta"}, guard_since=start - timedelta(days=3))
    await svc.tick()
    assert not fake.sent

    # 6) follow-up: um só, após 4 dias úteis, só para quem não respondeu nem pediu para sair
    await reset()
    ids = await seed(5)
    old = "now() - interval '15 days'"
    async with pool.acquire() as c:
        for w in ids:
            await c.execute(f"update outreach_queue set status = 'enviado', contacted_at = {old}, variation_id = 'x' where whatsapp_id = $1", w)
            await c.execute(f"update prospects set contacted_at = {old} where whatsapp_id = $1", w)
        await c.execute("update prospects set replied_at = now() where whatsapp_id = $1", ids[0])
        await c.execute("update prospects set opted_out_at = now() where whatsapp_id = $1", ids[1])
        await c.execute("update outreach_queue set contacted_at = now() - interval '1 day' where whatsapp_id = $1", ids[2])  # recente
    fake, clock, sleeps = FakeWaha(), [start], []
    svc = build(fake, clock, sleeps)
    async with pool.acquire() as c:
        await db.set_control(c, running=True, send_enabled=True, filters={"queue": "alta"}, guard_since=start - timedelta(days=30))
    async with pool.acquire() as c:
        await db.sync_status(c)
    sent, _ = await svc.run_batch(10, {"queue": "alta"})
    assert {chat for chat, _ in fake.sent} == {ids[3], ids[4]} and sent == 2
    assert all("Se não for" in t or "Se não tiver" in t or "me avise" in t for _, t in fake.sent)
    sent, _ = await svc.run_batch(10, {"queue": "alta"})
    assert sent == 0 and len(fake.sent) == 2                                  # só UM follow-up por número

    # 7) filtros por cidade/UF
    await reset()
    a = await seed(2, start=1)
    async with pool.acquire() as c:
        await c.execute("update outreach_queue set cidade_norm = 'campinas', uf = 'SP', cidade = 'Campinas' where whatsapp_id = $1", a[0])
        peek = await db.peek_first_contacts(c, {"queue": "alta", "cidade": "CAMPINAS"}, 10)
        assert [p["whatsapp_id"] for p in peek] == [a[0]]
        assert await db.peek_first_contacts(c, {"queue": "alta", "uf": "rj"}, 10) == []
        assert len(await db.peek_first_contacts(c, {"queue": "alta", "uf": "sp"}, 10)) == 2
        assert await db.peek_first_contacts(c, {"queue": "media"}, 10) == []

    # 8) confirmação de entrega mesmo sem o ID na resposta do envio: casa pelo número e pelo horário
    await reset()
    w = (await seed(3))[0]
    async with pool.acquire() as c:
        await c.execute(
            "insert into outreach_log (whatsapp_id, kind, result, msg_id, sent_at) values ($1, 'primeiro', 'sent', null, now() - interval '20 minutes')", w
        )
        await c.execute("insert into wa_outbound (msg_id, chat_id, cold, sent_at, ack) values ('XYZ', $1, true, now() - interval '20 minutes', 3)", w)
        rec = await db.recent_for_guard(c, datetime.now(TZ) - timedelta(days=1))
    assert len(rec) == 1 and rec[0]["acked"] is True, rec

    # 9) sessão do WAHA fora de WORKING: pausa na hora, sem tentar enviar
    await reset()
    await seed(5)
    fake, clock, sleeps = FakeWaha(), [start], []
    fake.session = "FAILED"
    svc = build(fake, clock, sleeps)
    async with pool.acquire() as c:
        await db.set_control(c, running=True, send_enabled=True, filters={"queue": "alta"}, guard_since=start - timedelta(days=3))
    sent, stop = await svc.run_batch(10, {"queue": "alta"})
    assert sent == 0 and stop == "kill_switch" and not fake.sent and not fake.checked
    async with pool.acquire() as c:
        ctrl = await db.get_control(c)
    assert not ctrl["running"] and "FAILED" in ctrl["paused_reason"]

    # 10) reinício do aquecimento: dias anteriores a warmup_from não contam
    await reset()
    w = (await seed(1))[0]
    async with pool.acquire() as c:
        await c.execute(
            "insert into outreach_log (whatsapp_id, kind, result, sent_at) values ($1, 'primeiro', 'sent', now() - interval '3 days'), ($1, 'primeiro', 'sent', now() - interval '2 days')", w
        )
        assert await db.sending_day_number(c, cfg.timezone) == 3
        assert await db.sending_day_number(c, cfg.timezone, datetime.now(TZ) - timedelta(hours=1)) == 1

    await pool.close()
    print("OK — fluxo com banco (bloqueios, idempotência, kill switch, cadência, aquecimento, follow-up, filtros)")


def main() -> None:
    test_messages()
    test_schedule()
    test_guard()
    print("OK — mensagens, janela/calendário/aquecimento e kill switch (puros)")
    url = os.environ.get("OUTREACH_TEST_DATABASE_URL")
    if url:
        asyncio.run(db_flow(url))
    else:
        print("(parte com banco ignorada: defina OUTREACH_TEST_DATABASE_URL apontando para um banco de teste)")


main()
