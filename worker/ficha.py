"""Ficha do cliente: tudo o que o técnico pergunta sobre um cliente numa chamada só (contato, piscinas, últimas
visitas com as leituras, tendência, próxima visita e cobranças em aberto).

Antes, "como está a piscina da Maria?" exigia várias ferramentas (busca, piscinas, visitas, cobranças, tendência):
mais chamadas ao modelo, mais custo e mais chance de errar. Aqui a consulta e o texto são determinísticos: a
ferramenta devolve a ficha pronta e o comando `ficha <nome>` responde sem chamar o modelo.
"""

import asyncpg
from zoneinfo import ZoneInfo

from readings import RANGES, fmt

_TZ = ZoneInfo("America/Sao_Paulo")
_SHOWN_VISITS = 3
_TREND_POINTS = 5
_MIN_TREND_POINTS = 3
# Variação mínima, entre o primeiro e o último valor da série, para chamar de "subindo" ou "caindo".
_TREND_STEP = {"ph": 0.2, "cloro_livre": 0.3, "alcalinidade": 10.0}
_LABELS = {"ph": "pH", "cloro_livre": "cloro", "alcalinidade": "alcalinidade"}
_ORDER = ("ph", "cloro_livre", "alcalinidade")


async def fetch_ficha(conn: asyncpg.Connection, client_id: str) -> dict | None:
    client = await conn.fetchrow(
        "select id, name, phone, address, notes, billing_day, active from clients where id = $1::uuid", client_id
    )
    if client is None:
        return None
    pools = await conn.fetch(
        """select id, nickname, volume_liters, monthly_fee, active from pools
           where client_id = $1::uuid order by active desc, nickname nulls last""",
        client_id,
    )
    visits = await conn.fetch(
        """select v.visit_date, v.checklist, v.notes, p.nickname
           from visits v join pools p on p.id = v.pool_id
           where p.client_id = $1::uuid and v.status = 'completed'
           order by v.visit_date desc limit $2""",
        client_id, _TREND_POINTS,
    )
    next_visit = await conn.fetchrow(
        """select v.scheduled_date, p.nickname
           from visits v join pools p on p.id = v.pool_id
           where p.client_id = $1::uuid and v.status = 'scheduled' and v.scheduled_date >= now()
           order by v.scheduled_date limit 1""",
        client_id,
    )
    charges = await conn.fetch(
        """select amount, status, due_date from charges
           where client_id = $1::uuid and status in ('pending', 'overdue')
           order by due_date nulls last""",
        client_id,
    )
    return {
        "client": dict(client),
        "pools": [dict(p) for p in pools],
        "visits": [dict(v) for v in visits],  # mais recente primeiro
        "next_visit": dict(next_visit) if next_visit else None,
        "charges": [dict(c) for c in charges],
    }


def _num(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _checklist(raw) -> dict:
    if isinstance(raw, str):
        import json
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


def _readings_line(checklist: dict) -> str:
    parts = []
    for key in _ORDER:
        value = _num(checklist.get(key))
        if value is not None:
            parts.append(f"{_LABELS[key]} {fmt(value)}")
    if "limpeza_filtro" in checklist:
        parts.append("filtro limpo" if checklist["limpeza_filtro"] else "filtro não limpo")
    return " · ".join(parts)


def trend(values_newest_first: list[float], key: str) -> str | None:
    """'7,0 → 7,2 → 7,4 (subindo)' a partir de 3+ leituras (da mais antiga para a mais nova)."""
    series = list(reversed(values_newest_first))
    if len(series) < _MIN_TREND_POINTS:
        return None
    step = _TREND_STEP[key]
    delta = series[-1] - series[0]
    pairs = list(zip(series, series[1:]))
    if all(b >= a for a, b in pairs) and delta >= step:
        word = "subindo"
    elif all(b <= a for a, b in pairs) and delta <= -step:
        word = "caindo"
    elif max(series) - min(series) >= 2 * step:
        # Foi e voltou: comparar só a primeira com a última leitura diria "subindo" para 7,1 → 9 → 7,3.
        word = "oscilando"
    else:
        word = "estável"
    return " → ".join(fmt(v) for v in series) + f" ({word})"


def _money(value) -> str:
    return f"R$ {float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def format_ficha(data: dict, today=None) -> str:
    client, pools, visits = data["client"], data["pools"], data["visits"]
    charges, next_visit = data["charges"], data["next_visit"]
    today = today or __import__("datetime").datetime.now(_TZ).date()
    out = [f"👤 *{client['name']}*" + ("" if client["active"] else " — INATIVO")]
    contact = [x for x in (client.get("phone"), client.get("address")) if x]
    if contact:
        out.append("📞 " + " · ".join(contact))
    if client.get("billing_day"):
        out.append(f"💰 Cobrança no dia {client['billing_day']}")
    if client.get("notes"):
        out.append(f"📝 {client['notes']}")

    active_pools = [p for p in pools if p["active"]]
    if active_pools:
        out += ["", "🏊 *Piscinas*"]
        for p in active_pools:
            bits = [p.get("nickname") or "Piscina"]
            volume = _num(p.get("volume_liters"))
            if volume:
                bits.append(f"{int(volume):,} L".replace(",", "."))
            fee = _num(p.get("monthly_fee"))
            if fee:
                bits.append(f"{_money(fee)}/mês")
            out.append("• " + " — ".join(bits))
    elif not pools:
        out += ["", "🏊 Nenhuma piscina cadastrada."]

    if visits:
        out += ["", "🧪 *Últimas visitas*"]
        for v in visits[:_SHOWN_VISITS]:
            when = v["visit_date"].astimezone(_TZ).strftime("%d/%m") if v["visit_date"] else "—"
            line = _readings_line(_checklist(v["checklist"])) or "sem medições"
            out.append(f"• {when} — {line}" + (f" · {v['notes']}" if v.get("notes") else ""))
        trends = []
        for key in _ORDER:
            values = [_num(_checklist(v["checklist"]).get(key)) for v in visits]
            values = [x for x in values if x is not None]
            text = trend(values, key)
            if text:
                trends.append(f"{_LABELS[key]}: {text}")
        out += [f"Tendência — {t}" for t in trends]
        last = _checklist(visits[0]["checklist"])
        for key in _ORDER:
            value = _num(last.get(key))
            low, high = RANGES[key]["typical"]
            if value is not None and not (low <= value <= high):
                out.append(f"⚠️ {_LABELS[key]} {fmt(value)} na última visita: fora do comum ({fmt(low)} a {fmt(high)})")
    else:
        out += ["", "🧪 Nenhuma visita concluída ainda."]

    if next_visit:
        when = next_visit["scheduled_date"].astimezone(_TZ).strftime("%d/%m")
        where = f" ({next_visit['nickname']})" if next_visit.get("nickname") else ""
        out += ["", f"📅 Próxima visita: {when}{where}"]

    if charges:
        total = sum(float(c["amount"]) for c in charges)
        overdue = [c for c in charges if c["status"] == "overdue"]
        line = f"💳 Em aberto: {_money(total)} ({len(charges)} cobrança(s))"
        if overdue:
            oldest = min((c["due_date"] for c in overdue if c["due_date"]), default=None)
            days = f", a mais antiga há {(today - oldest).days} dia(s)" if oldest else ""
            line += f" — {len(overdue)} atrasada(s) ({_money(sum(float(c['amount']) for c in overdue))}{days})"
        out += ["", line]
    else:
        out += ["", "💳 Sem cobranças em aberto. ✅"]
    return "\n".join(out)
