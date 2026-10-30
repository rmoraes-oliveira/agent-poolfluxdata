"""Laço de envio da prospecção. Roda como serviço próprio (`outreach`), ocioso até o comando `run --send`.

Regras que não dependem de configuração: só envia a quem está em prospects E na fila (reconferido logo
antes de cada envio), nunca duas vezes ao mesmo número, nunca depois de um erro incerto, e para sozinho
no kill switch (só volta com um novo `run`)."""

import asyncio
import random
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import asyncpg
import httpx

from . import db, messages, schedule
from .config import Config
from .guard import kill_switch_reason
from .wahaclient import Waha

LANES = ("wa:slot:tech", "wa:slot:client")  # chaves do worker/outbound.py: aqui só OLHAMOS, nunca reservamos


def mask(whatsapp_id: str) -> str:
    digits = "".join(c for c in whatsapp_id.split("@")[0] if c.isdigit())
    return f"***{digits[-4:]}"


class Outreach:
    def __init__(self, cfg: Config, pool: asyncpg.Pool, waha: Waha, data: dict, *, redis=None, rng=None,
                 clock=None, sleep=asyncio.sleep, notify=None):
        self.cfg, self.pool, self.waha, self.data, self.redis = cfg, pool, waha, data, redis
        self.rng = rng or random.Random()
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.sleep = sleep
        self._notify = notify
        self.tz = ZoneInfo(cfg.timezone)

    # ── utilidades ────────────────────────────────────────────────────────────────
    def log(self, text: str) -> None:
        print(f"{self.clock().astimezone(self.tz):%Y-%m-%d %H:%M:%S} [outreach] {text}", flush=True)

    async def notify(self, text: str) -> None:
        self.log(text)
        if self._notify:
            await self._notify(text)
        elif self.cfg.slack_url:
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    await client.post(self.cfg.slack_url, json={"text": f"PoolFlux outreach: {text}"})
            except Exception as err:  # noqa: BLE001 — alerta nunca derruba o serviço
                self.log(f"falha ao avisar no Slack: {err}")

    async def pause(self, reason: str) -> None:
        async with self.pool.acquire() as conn:
            await db.set_control(conn, running=False, paused_reason=reason, paused_at=self.clock())
        await self.notify(f"ENVIO PAUSADO pelo kill switch: {reason}. Retome só com `outreach run --send`.")

    async def _wait_lanes(self) -> None:
        """Mensagens dos técnicos têm prioridade: se as pistas do worker estão ocupadas, espera."""
        if self.redis is None:
            return
        for _ in range(24):
            try:
                busy = False
                now_ms = int(time.time() * 1000)
                for key in LANES:
                    value = await self.redis.get(key)
                    if value and int(value) > now_ms + 1000:
                        busy = True
                if not busy:
                    return
            except Exception:  # noqa: BLE001 — sem Redis, segue sem coordenar
                return
            await self.sleep(5)

    # ── envio de uma mensagem ─────────────────────────────────────────────────────
    async def send_one(self, cand: dict) -> str:
        """Devolve 'sent' | 'erro' | 'sem_whatsapp' | 'bloqueado'. Nunca levanta exceção."""
        wid, kind = cand["whatsapp_id"], cand["kind"]
        async with self.pool.acquire() as conn:
            reasons = await db.blocking_reasons(conn, wid, kind)
            if reasons:
                await db.mark_blocked(conn, wid, kind, reasons)
                self.log(f"{mask(wid)} bloqueado: {','.join(reasons)}")
                return "bloqueado"
        try:
            exists, chat_id = await self.waha.check_exists(wid)
        except Exception as err:  # noqa: BLE001
            return await self._fail(cand, "erro", f"check_exists: {type(err).__name__}: {err}")
        if not exists:
            return await self._fail(cand, "sem_whatsapp", "numero_sem_whatsapp")

        async with self.pool.acquire() as conn:
            ctrl = await db.get_control(conn)
            state = ctrl["last_state"]
            if kind == "primeiro":
                text, variation_id, state = messages.build_first_contact(self.data, cand["nome"], self.rng, state)
            else:
                text, variation_id, state = messages.build_followup(self.data, cand["nome"], state)

        lo, hi = self.cfg.typing_seconds
        try:
            await self.waha.typing(chat_id, True)
            await self.sleep(self.rng.uniform(lo, max(lo, min(hi, lo + len(text) / 100))))
            await self.waha.typing(chat_id, False)
        except Exception as err:  # noqa: BLE001 — digitando é cosmético: não impede o envio
            self.log(f"{mask(wid)} falha ao simular digitação (segue): {type(err).__name__}")

        try:
            msg_id = await self.waha.send_text(chat_id, text)
        except Exception as err:  # noqa: BLE001 — sem retry: pode ter saído mesmo com erro (timeout)
            return await self._fail(cand, "erro", f"send: {type(err).__name__}: {err}")
        async with self.pool.acquire() as conn:
            await db.mark_sent(conn, wid, kind, variation_id, msg_id)
            await db.set_control(conn, last_state=state)
        self.log(f"{mask(wid)} {kind} enviado ({variation_id})")
        return "sent"

    async def _fail(self, cand: dict, result: str, error: str) -> str:
        async with self.pool.acquire() as conn:
            await db.mark_failure(conn, cand["whatsapp_id"], cand["kind"], result, error)
        self.log(f"{mask(cand['whatsapp_id'])} {cand['kind']} {result}: {error[:120]}")
        return result

    # ── escolha do próximo número ─────────────────────────────────────────────────
    async def next_candidate(self, filters: dict) -> dict | None:
        today = self.clock().astimezone(self.tz).date()
        async with self.pool.acquire() as conn:
            for due in await db.due_followups(conn, filters, self.cfg.followup_business_days):
                contacted = due["contacted_at"].astimezone(self.tz).date()
                if schedule.add_business_days(contacted, self.cfg.followup_business_days, self.cfg.extra_holidays) <= today:
                    claimed = await db.claim_followup(conn, due["whatsapp_id"])
                    if claimed:
                        return claimed
            return await db.claim_first_contact(conn, filters)

    # ── lote e ciclo ──────────────────────────────────────────────────────────────
    async def run_batch(self, size: int, filters: dict) -> tuple[int, str | None]:
        """Envia até `size` mensagens. Devolve (enviadas, motivo de parada ou None)."""
        sent = 0
        for i in range(size):
            async with self.pool.acquire() as conn:
                ctrl = await db.get_control(conn)
                if not ctrl["running"]:
                    return sent, "parado"
                reason = kill_switch_reason(self.cfg, await db.recent_for_guard(conn, ctrl["guard_since"]))
            if reason:
                await self.pause(reason)
                return sent, "kill_switch"
            if not schedule.in_window(self.clock(), self.cfg):
                return sent, "fora_da_janela"
            # a sessão do WhatsApp caiu? (foi o que aconteceu em 20/10): para na hora, sem esperar os erros
            try:
                session = await self.waha.session_status()
            except Exception as err:  # noqa: BLE001
                session = f"inacessível ({type(err).__name__})"
            if session != "WORKING":
                await self.pause(f"sessão do WAHA em {session}")
                return sent, "kill_switch"
            await self._wait_lanes()
            cand = await self.next_candidate(filters)
            if cand is None:
                return sent, "fila_vazia"
            result = await self.send_one(cand)
            if result == "sent":
                sent += 1
                async with self.pool.acquire() as conn:
                    if ctrl["remaining_limit"] is not None:
                        left = max(0, ctrl["remaining_limit"] - 1)
                        await db.set_control(conn, remaining_limit=left)
                        if left == 0:
                            await db.set_control(conn, running=False, paused_reason="limite do run atingido")
                            return sent, "limite"
                if i < size - 1:
                    lo, hi = self.cfg.message_gap_seconds
                    await self.sleep(self.rng.uniform(lo, hi))
            elif result != "bloqueado":
                # número sem WhatsApp ou erro: também não encadeia consultas em rajada
                await self.sleep(self.rng.uniform(3, 8))
        return sent, None

    async def tick(self) -> float:
        """Uma passada do laço. Devolve quantos segundos esperar até a próxima."""
        poll = self.cfg.poll_seconds
        async with self.pool.acquire() as conn:
            await db.recover_stuck(conn)
            await db.sync_status(conn)
            ctrl = await db.get_control(conn)
        if not ctrl["running"]:
            return poll
        now = self.clock()
        if not schedule.in_window(now, self.cfg):
            return min(60.0, max(poll, (schedule.next_window_start(now, self.cfg) - now).total_seconds()))
        if ctrl["next_batch_at"] and now < ctrl["next_batch_at"]:
            return min(poll, (ctrl["next_batch_at"] - now).total_seconds())

        async with self.pool.acquire() as conn:
            reason = kill_switch_reason(self.cfg, await db.recent_for_guard(conn, ctrl["guard_since"]))
            day = await db.sending_day_number(conn, self.cfg.timezone, ctrl.get("warmup_from"))
            done = await db.sent_today(conn, self.cfg.timezone)
        if reason:
            await self.pause(reason)
            return poll
        cap = schedule.warmup_cap(day, self.cfg, ctrl["no_warmup"])
        room = cap - done
        if room <= 0:
            return poll * 4  # teto do dia atingido: espera o próximo dia útil
        size = min(self.cfg.batch_size, room)
        if ctrl["remaining_limit"] is not None:
            size = min(size, ctrl["remaining_limit"])
        self.log(f"lote de até {size} (dia {day} de envio, teto {cap}, enviadas hoje {done})")
        sent, stop = await self.run_batch(size, ctrl["filters"])

        async with self.pool.acquire() as conn:
            if stop == "fila_vazia" and await db.pending_future_work(conn) == 0:
                await db.set_control(conn, running=False, paused_reason="fila concluída")
                await self.notify("fila concluída: nada mais a enviar nem follow-up a vencer.")
                return poll
            if stop in ("kill_switch", "parado", "limite"):
                return poll
            gap = self.rng.uniform(*self.cfg.batch_gap_minutes) * 60
            await db.set_control(conn, next_batch_at=self.clock() + timedelta(seconds=gap))
        self.log(f"lote terminou ({sent} enviadas, parada: {stop or 'completo'}); próximo em {gap / 60:.0f} min")
        return poll

    async def serve(self) -> None:
        self.log("serviço de prospecção no ar (ocioso até `outreach run --send`)")
        while True:
            try:
                wait = await self.tick()
            except Exception as err:  # noqa: BLE001 — o serviço não morre por um erro isolado
                self.log(f"erro no ciclo: {type(err).__name__}: {err}")
                wait = 30.0
            await self.sleep(wait)
