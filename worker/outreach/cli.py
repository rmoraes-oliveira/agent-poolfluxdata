"""Comandos do envio de prospecção (rodam dentro do container `outreach`; use scripts/outreach.py no host).

  import-prospects ARQUIVO.csv    cadastra em prospects e na fila (upsert; nunca duplica)
  preview --limit 20              mostra as mensagens que sairiam, sem enviar nem gravar nada
  run [--send]                    sem --send: simula um lote (dry-run). Com --send: liga o envio contínuo
  status                          painel: enviados hoje, erros, respostas, pendentes
  stop                            para com segurança (termina a mensagem em andamento)
  serve                           o laço do serviço (é o comando do container)
"""

import argparse
import asyncio
import csv
import os
import re
import sys
import random
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import asyncpg

from . import db, messages, schedule
from .config import Config
from .service import Outreach, mask
from .wahaclient import Waha

WID_RE = re.compile(r"^55\d{10,11}@c\.us$")


def _filters(args) -> dict:
    f = {"queue": getattr(args, "queue", None) or "alta"}
    for key in ("cidade", "uf", "origem"):
        if getattr(args, key, None):
            f[key] = getattr(args, key)
    return f


def _add_filters(p: argparse.ArgumentParser) -> None:
    p.add_argument("--queue", default="alta", help="fila a enviar (padrão: alta)")
    p.add_argument("--cidade")
    p.add_argument("--uf")
    p.add_argument("--origem", help="origem do prospect (cnpj, googlemaps...)")


async def _connect() -> asyncpg.Connection:
    return await asyncpg.connect(os.environ["DATABASE_URL"])


def _load_details(paths: list[str]) -> dict[str, tuple[str | None, str | None]]:
    """whatsapp_id -> (cidade, uf) a partir de leads_cnpj.csv (cidade, uf) e leads_googlemaps.csv ("Cidade/UF")."""
    out: dict[str, tuple[str | None, str | None]] = {}
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                digits = re.sub(r"\D", "", row.get("whatsapp", ""))
                if not digits:
                    continue
                digits = digits if digits.startswith("55") else "55" + digits
                cidade, uf = (row.get("cidade") or "").strip(), (row.get("uf") or "").strip()
                if "/" in cidade and not uf:
                    cidade, _, uf = cidade.rpartition("/")
                out[f"{digits}@c.us"] = (cidade or None, (uf or "").upper()[:2] or None)
    return out


async def cmd_import(args) -> None:
    queue = args.queue_name or re.sub(r"^prospects_import_|\.csv$", "", Path(args.arquivo).name)
    details = _load_details(args.details or [])
    rows, invalid = [], 0
    with open(args.arquivo, encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            wid = (row.get("whatsapp_id") or "").strip()
            if not WID_RE.match(wid):
                invalid += 1
                continue
            rows.append((wid, (row.get("nome") or "").strip() or None, (row.get("perfil") or "").strip() or None,
                         (row.get("origem") or "import").strip()))
    conn = await _connect()
    try:
        tenants = {r["whatsapp_id"] for r in await conn.fetch("select whatsapp_id from tenant_phones")}
        rows = [r for r in rows if r[0] not in tenants]
        before_p = await conn.fetchval("select count(*) from prospects")
        before_q = await conn.fetchval("select count(*) from outreach_queue")
        async with conn.transaction():
            await conn.executemany(
                "insert into prospects (whatsapp_id, nome, perfil, origem) values ($1, $2, $3, $4) on conflict (whatsapp_id) do nothing", rows
            )
            await conn.executemany(
                """insert into outreach_queue (whatsapp_id, queue, cidade, cidade_norm, uf) values ($1, $2, $3, $4, $5)
                   on conflict (whatsapp_id) do nothing""",
                [(w, queue, details.get(w, (None, None))[0], db.norm_city(details.get(w, (None, None))[0]),
                  details.get(w, (None, None))[1]) for w, *_ in rows],
            )
        after_p = await conn.fetchval("select count(*) from prospects")
        after_q = await conn.fetchval("select count(*) from outreach_queue")
        print(f"fila '{queue}': {len(rows)} linhas válidas ({invalid} inválidas, {len(tenants)} técnicos ignorados); "
              f"prospects +{after_p - before_p}, fila +{after_q - before_q}; "
              f"com cidade: {sum(1 for w, *_ in rows if details.get(w, (None,))[0])}")
    finally:
        await conn.close()


async def cmd_preview(args) -> None:
    cfg = Config.from_env()
    data = messages.load_messages(cfg.messages_file)
    conn = await _connect()
    try:
        ctrl = await db.get_control(conn)
        cands = await db.peek_first_contacts(conn, _filters(args), args.limit)
        state, rng = dict(ctrl["last_state"]), random.Random()
        for n, c in enumerate(cands, 1):
            text, vid, state = messages.build_first_contact(data, c["nome"], rng, state)
            print(f"[{n}] {mask(c['whatsapp_id'])} | {c['nome']} | {c['cidade'] or '?'}/{c['uf'] or '?'} | variação {vid}")
            print("    " + text.replace("\n", "\n    ") + "\n")
        print(f"{len(cands)} mensagem(ns) de pré-visualização. Nada foi enviado nem gravado.")
    finally:
        await conn.close()


async def cmd_run(args) -> None:
    cfg = Config.from_env()
    filters = _filters(args)
    conn = await _connect()
    try:
        if not args.send:
            data = messages.load_messages(cfg.messages_file)
            ctrl = await db.get_control(conn)
            day = await db.sending_day_number(conn, cfg.timezone, ctrl.get("warmup_from"))
            cap = schedule.warmup_cap(day, cfg, args.sem_aquecimento)
            done = await db.sent_today(conn, cfg.timezone)
            now = datetime.now(timezone.utc)
            print(f"DRY-RUN — nada será enviado. Dia {day} de envio, teto de hoje {cap} (enviadas {done}).")
            print(f"Janela {cfg.window_start_hour}h–{cfg.window_end_hour}h, dias úteis: agora "
                  f"{'ABERTA' if schedule.in_window(now, cfg) else 'FECHADA, abre ' + schedule.next_window_start(now, cfg).astimezone(ZoneInfo(cfg.timezone)).strftime('%d/%m %H:%M')}.")
            size = min(cfg.batch_size, max(0, cap - done), args.limit or cfg.batch_size)
            cands = await db.peek_first_contacts(conn, filters, size)
            state, rng = dict(ctrl["last_state"]), random.Random()
            for n, c in enumerate(cands, 1):
                text, vid, state = messages.build_first_contact(data, c["nome"], rng, state)
                print(f"  lote[{n}] {mask(c['whatsapp_id'])} {c['nome']} -> variação {vid} ({len(text)} caracteres)")
            print(f"Simulado: {len(cands)} envio(s) neste lote, depois pausa de {cfg.batch_gap_minutes[0]:.0f}–{cfg.batch_gap_minutes[1]:.0f} min.")
            print("Para enviar de verdade: run --send")
            return
        await db.set_control(
            conn, running=True, send_enabled=True, no_warmup=args.sem_aquecimento, filters=filters,
            remaining_limit=args.limit, paused_reason=None, paused_at=None, guard_since=datetime.now(timezone.utc),
            next_batch_at=None,
            **({"warmup_from": datetime.now(timezone.utc)} if args.reiniciar_aquecimento else {}),
        )
        print(f"Envio LIGADO (filtros: {filters}, limite: {args.limit or 'sem limite'}, "
              f"aquecimento: {'DESLIGADO' if args.sem_aquecimento else 'ligado'}). "
              "O serviço `outreach` assume na próxima janela de horário. Acompanhe com `status`, pare com `stop`.")
    finally:
        await conn.close()


async def cmd_status(args) -> None:
    cfg = Config.from_env()
    conn = await _connect()
    try:
        ctrl = await db.get_control(conn)
        s = await db.stats(conn, cfg.timezone)
        day = await db.sending_day_number(conn, cfg.timezone, ctrl.get("warmup_from"))
        cap = schedule.warmup_cap(day, cfg, ctrl["no_warmup"])
        now = datetime.now(timezone.utc)
        state = "LIGADO" if ctrl["running"] else "PARADO"
        print(f"Envio: {state}" + (f" — motivo: {ctrl['paused_reason']}" if ctrl["paused_reason"] else ""))
        print(f"Janela agora: {'aberta' if schedule.in_window(now, cfg) else 'fechada'} | dia {day} de envio, teto {cap}")
        t = s["today"]
        print(f"Hoje: {t['enviados']} enviados, {t['erros']} erros, {t['sem_whatsapp']} sem WhatsApp, {t['bloqueados']} bloqueados")
        bs = s["by_status"]
        print("Fila: " + ", ".join(f"{k}={bs.get(k, 0)}" for k in ("pendente", "enviado", "respondeu", "nao_abordar", "erro")))
        c = s["contacted"]
        print(f"Contatados: {c} | responderam: {s['replies']} ({s['replies'] / c:.0%})" if c else "Contatados: 0")
        if c:
            print(f"Pediram para sair: {s['optouts']} ({s['optouts'] / c:.0%})")
    finally:
        await conn.close()


async def cmd_stop(args) -> None:
    conn = await _connect()
    try:
        await db.set_control(conn, running=False, paused_reason="stop manual")
        print("Envio PARADO. A mensagem em andamento termina; nada novo sai.")
    finally:
        await conn.close()


async def cmd_serve(args) -> None:
    cfg = Config.from_env()
    data = messages.load_messages(cfg.messages_file)
    pool = await asyncpg.create_pool(os.environ["DATABASE_URL"], min_size=1, max_size=4)
    redis = None
    if os.environ.get("REDIS_URL"):
        from redis.asyncio import Redis

        redis = Redis.from_url(os.environ["REDIS_URL"])
    waha = Waha(cfg)
    try:
        await Outreach(cfg, pool, waha, data, redis=redis).serve()
    finally:
        await waha.close()
        await pool.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="outreach", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("import-prospects")
    p.add_argument("arquivo")
    p.add_argument("--queue-name", help="nome da fila (padrão: o do arquivo, ex. prospects_import_alta.csv -> alta)")
    p.add_argument("--details", action="append", help="CSV de detalhes (leads_cnpj.csv / leads_googlemaps.csv) para cidade/UF")
    p = sub.add_parser("preview")
    p.add_argument("--limit", type=int, default=20)
    _add_filters(p)
    p = sub.add_parser("run")
    p.add_argument("--send", action="store_true", help="envio real (sem isto é dry-run)")
    p.add_argument("--dry-run", action="store_true", help="(padrão) só simula")
    p.add_argument("--limit", type=int, help="máximo de envios neste run")
    p.add_argument("--sem-aquecimento-eu-aceito-o-risco", dest="sem_aquecimento", action="store_true")
    p.add_argument("--reiniciar-aquecimento", action="store_true", help="recomeça o aquecimento no dia 1 (teto 10, 20, 40)")
    _add_filters(p)
    sub.add_parser("status")
    sub.add_parser("stop")
    sub.add_parser("serve")
    args = parser.parse_args()
    if args.cmd == "run" and args.send and args.dry_run:
        sys.exit("use --send OU --dry-run, não os dois")
    handler = {"import-prospects": cmd_import, "preview": cmd_preview, "run": cmd_run, "status": cmd_status,
               "stop": cmd_stop, "serve": cmd_serve}[args.cmd]
    asyncio.run(handler(args))
