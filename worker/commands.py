"""Consultas curtas respondidas direto do banco, sem chamar o LLM.

O técnico manda "agenda", "pendentes", "cliente maria"... e a resposta sai de
um SELECT + template. Só LEITURA: tudo que escreve (cadastrar, cobrar,
agendar, cancelar) continua no agente, que interpreta texto livre e passa pela
confirmação de ações irreversíveis.

A mensagem inteira precisa casar com um padrão. Frase longa ou diferente do
padrão ("o que tenho na agenda amanhã de manhã?") devolve None e segue para o
agente como antes: na dúvida, o LLM decide. As funções de consulta são as mesmas
tools do agente (só dependem de `run_context.dependencies["conn"]`), então o SQL
e o isolamento por tenant (RLS via app.tenant_id, já setado pelo worker) são os
mesmos nos dois caminhos.
"""

import os
import re
import unicodedata
from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from ficha import fetch_ficha, format_ficha
from tools._shared import resolve_client_id
from tools.billing import check_pending_charges
from tools.clients import search_client
from tools.pools import search_client_pools
from tools.scheduling import list_schedule
from tools.visits import list_recent_visits

_TZ = ZoneInfo(os.environ.get("TZ", "America/Sao_Paulo"))
_MAX_NAME_LEN = 60
_MAX_NAME_WORDS = 4
_WEEKDAYS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")

HELP_TEXT = (
    "Atalhos que respondo na hora:\n"
    "• *agenda* (ou *agenda 3 dias*, *agenda semana*)\n"
    "• *pendentes* (ou *pendentes da Maria*)\n"
    "• *clientes*\n"
    "• *cliente Maria*\n"
    "• *ficha da Maria* (tudo sobre o cliente de uma vez)\n"
    "• *piscinas Maria*\n"
    "• *visitas* (ou *visitas da Maria*)\n"
    "\n"
    "Para qualquer outra coisa, é só escrever normalmente "
    "(ex.: \"fiz a piscina da Maria, pH 7.2\")."
)


def _fold(text: str) -> tuple[str, list[int]]:
    """Minúsculas, sem acento nem pontuação, espaços colapsados, e para cada
    caractere do resultado o índice correspondente no texto ORIGINAL. O padrão
    casa no texto dobrado, mas o nome buscado sai do original: o ilike do
    Postgres não ignora acento ("joao" não acha "João")."""
    chars: list[str] = []
    origin: list[int] = []
    prev_space = True
    for i, ch in enumerate(text):
        folded = "".join(
            c for c in unicodedata.normalize("NFKD", ch.lower()) if not unicodedata.combining(c)
        )
        for c in folded:
            if not (c.isalnum() or c == "_"):
                c = " "
            if c == " ":
                if prev_space:
                    continue
                prev_space = True
            else:
                prev_space = False
            chars.append(c)
            origin.append(i)
    if chars and chars[-1] == " ":
        chars.pop()
        origin.pop()
    return "".join(chars), origin


def _money(value) -> str:
    formatted = f"{float(value):,.2f}"
    return "R$ " + formatted.replace(",", "X").replace(".", ",").replace("X", ".")


def _day(value: date | datetime | None) -> str:
    if value is None:
        return "sem data"
    if isinstance(value, datetime):
        value = value.astimezone(_TZ)
    return f"{_WEEKDAYS[value.weekday()]} {value:%d/%m}"


# Palavras que, depois do comando, indicam outra intenção (período, cadastro
# novo...) e não um nome. Nesses casos o comando não responde e o agente decide.
_NOT_A_NAME = frozenset({
    "hoje", "amanha", "semana", "da semana", "esta semana", "essa semana",
    "mes", "do mes", "este mes", "esse mes", "novo", "nova", "atrasadas",
    "atrasados", "vencidas", "vencidos",
})


# Primeira palavra que indica período/quantidade, não nome de cliente.
_NOT_A_NAME_START = frozenset({
    "hoje", "ontem", "amanha", "semana", "mes", "ano", "dia", "dias", "ultimo",
    "ultima", "ultimos", "ultimas", "proximo", "proxima", "proximos", "proximas",
    "este", "esta", "esse", "essa", "novo", "nova", "todos", "todas", "tenho",
    "que", "quais", "qual", "eu",
})


def _pool(row: dict) -> str:
    return f" ({row['pool']})" if row.get("pool") else ""


def _clean_name(raw: str | None) -> str | None:
    name = (raw or "").strip()[:_MAX_NAME_LEN]
    folded = _fold(name)[0]
    if not folded or folded in _NOT_A_NAME or folded.split()[0] in _NOT_A_NAME_START:
        return None
    # Frase solta ("tenho agendadas nos proximos 3 dias") não é nome: segue ao agente.
    if len(folded.split()) > _MAX_NAME_WORDS or any(c.isdigit() for c in folded):
        return None
    return name


# ── formatação ───────────────────────────────────────────────────────────────

def _fmt_schedule(rows: list[dict], days: int) -> str:
    if not rows:
        return f"Nenhuma visita agendada nos próximos {days} dia(s)."
    lines = [f"📅 *Agenda — próximos {days} dia(s)*"]
    current = None
    for row in rows:
        day = _day(row["scheduled_date"])
        if day != current:
            lines.append(f"\n*{day}*")
            current = day
        address = f" — {row['address']}" if row.get("address") else ""
        lines.append(f"• {row['client']}{_pool(row)}{address}")
    return "\n".join(lines)


def _fmt_pending(rows: list[dict], client: str | None) -> str:
    scope = f" de {client}" if client else ""
    if not rows:
        return f"Nenhuma cobrança pendente{scope}. ✅"
    total = sum(float(r["amount"]) for r in rows)
    lines = [f"💰 *Cobranças pendentes{scope}*"]
    for row in rows:
        late = " ⚠️ atrasada" if row["status"] == "overdue" else ""
        lines.append(
            f"• {row['client']}: {_money(row['amount'])} — vence {_day(row['due_date'])}{late}"
        )
    lines.append(f"\nTotal: {_money(total)}")
    return "\n".join(lines)


def _fmt_clients(rows: list[dict]) -> str:
    if not rows:
        return "Nenhum cliente ativo cadastrado."
    lines = [f"👥 *Clientes ativos ({len(rows)})*"]
    for row in rows:
        phone = f" — {row['phone']}" if row.get("phone") else ""
        lines.append(f"• {row['name']}{phone}")
    return "\n".join(lines)


def _fmt_client_search(rows: list[dict], name: str) -> str:
    if not rows:
        return f"Não encontrei cliente com \"{name}\"."
    lines = []
    for row in rows:
        lines.append(f"*{row['name']}*")
        if row.get("phone"):
            lines.append(f"Telefone: {row['phone']}")
        if row.get("address"):
            lines.append(f"Endereço: {row['address']}")
        if row.get("billing_day"):
            lines.append(f"Cobrança: dia {row['billing_day']}")
        lines.append("")
    return "\n".join(lines).strip()


def _fmt_pools(rows: list[dict], name: str) -> str:
    if not rows:
        return f"Não encontrei piscinas para \"{name}\"."
    lines = [f"🏊 *Piscinas — {name}*"]
    for row in rows:
        volume = f", {int(row['volume_liters']):,} L".replace(",", ".") if row.get("volume_liters") else ""
        fee = f", {_money(row['monthly_fee'])}/mês" if row.get("monthly_fee") else ""
        lines.append(f"• {row['client']} — {row['nickname']}{volume}{fee}")
    return "\n".join(lines)


def _fmt_visits(rows: list[dict], scope: str | None) -> str:
    where = f" de {scope}" if scope else ""
    if not rows:
        return f"Nenhuma visita concluída nos últimos 30 dias{where}."
    lines = [f"🧾 *Últimas visitas{where}*"]
    for row in rows:
        lines.append(f"• {_day(row['visit_date'])} — {row['client']}{_pool(row)}")
    return "\n".join(lines)


# ── comandos ─────────────────────────────────────────────────────────────────

async def _agenda(conn, days: int) -> str:
    days = max(1, min(days, 30))
    ctx = SimpleNamespace(dependencies={"conn": conn})
    return _fmt_schedule(await list_schedule(ctx, days=days), days)


async def _pendentes(conn, client: str | None) -> str:
    ctx = SimpleNamespace(dependencies={"conn": conn})
    rows = await check_pending_charges(ctx, client_name=client)
    return _fmt_pending(rows, client)


async def _clientes(conn) -> str:
    rows = await conn.fetch(
        "select name, phone from clients where active order by name limit 30"
    )
    return _fmt_clients([dict(r) for r in rows])


async def _cliente(conn, name: str) -> str:
    ctx = SimpleNamespace(dependencies={"conn": conn})
    return _fmt_client_search(await search_client(name, ctx), name)


async def _piscinas(conn, name: str) -> str:
    ctx = SimpleNamespace(dependencies={"conn": conn})
    return _fmt_pools(await search_client_pools(ctx, client_name=name), name)


async def _visitas(conn, scope: str | None) -> str:
    ctx = SimpleNamespace(dependencies={"conn": conn})
    return _fmt_visits(await list_recent_visits(ctx, pool_nickname_or_client=scope), scope)


# Frases de enchimento aceitas antes do comando ("me mostra", "quais sao", ...).
_LEAD = r"(?:(?:me )?(?:mostra|mostre|lista|listar|ver|quais sao|quais|qual e) )?(?:(?:o|a|os|as|meu|minha|meus|minhas) )?"

_ROUTES: list[tuple[re.Pattern, object]] = []


def _route(pattern: str):
    def register(handler):
        _ROUTES.append((re.compile(rf"^{pattern}$"), handler))
        return handler
    return register


@_route(r"(?:menu|ajuda|comandos|help|atalhos)")
async def _route_help(conn, m, g):
    return HELP_TEXT


@_route(_LEAD + r"(?:agenda|proximas visitas)(?: (?P<n>\d{1,2})(?: dias?)?| (?P<w>semana|da semana))?")
async def _route_agenda(conn, m, g):
    days = 7 if m.group("w") else int(m.group("n") or 7)
    return await _agenda(conn, days)


@_route(_LEAD + r"(?:pendentes|pendencias|cobrancas(?: pendentes)?|cobrancas em aberto)(?: (?:de|do|da) (?P<c>.+))?")
async def _route_pendentes(conn, m, g):
    name = _clean_name(g.get("c"))
    if g.get("c") and name is None:
        return None  # "pendentes hoje" etc.: deixa o agente interpretar
    return await _pendentes(conn, name)


@_route(_LEAD + r"(?:clientes|clientes ativos|quem sao meus clientes|quem sao os meus clientes)")
async def _route_clientes(conn, m, g):
    return await _clientes(conn)


async def _ficha(conn, name: str) -> str:
    client_id, error = await resolve_client_id(conn, None, name)
    if error:
        if "candidates" in error:
            names = ", ".join(c["name"] for c in error["candidates"])
            return f"Mais de um cliente com esse nome: {names}. Use o nome completo."
        return f"Não encontrei cliente ativo com \"{name}\"."
    data = await fetch_ficha(conn, client_id)
    return format_ficha(data) if data else f"Não encontrei cliente ativo com \"{name}\"."


@_route(r"(?:ficha|resumo) (?:(?:do|da|de) )?(?:cliente )?(?P<c>.+)")
async def _route_ficha(conn, m, g):
    name = _clean_name(g.get("c"))
    return await _ficha(conn, name) if name else None


@_route(r"cliente (?P<c>.+)")
async def _route_cliente(conn, m, g):
    name = _clean_name(g.get("c"))
    return await _cliente(conn, name) if name else None


# Só o plural: "piscina da Maria de 30 mil litros" é cadastro/resposta ao agente.
@_route(r"piscinas (?:(?:de|do|da) )?(?P<c>.+)")
async def _route_piscinas(conn, m, g):
    name = _clean_name(g.get("c"))
    return await _piscinas(conn, name) if name else None


@_route(_LEAD + r"(?:ultimas visitas|visitas recentes|visitas)(?: (?:de|do|da) (?P<c>.+))?")
async def _route_visitas(conn, m, g):
    name = _clean_name(g.get("c"))
    if g.get("c") and name is None:
        return None  # "visitas hoje", "visitas da semana": agente
    return await _visitas(conn, name)


async def try_command(conn, text: str) -> str | None:
    """Resposta pronta se `text` é um comando de consulta; None para seguir ao
    agente. `conn` já precisa ter app.tenant_id setado (RLS)."""
    folded, origin = _fold(text)
    if not folded or len(folded) > 80:
        return None
    for pattern, handler in _ROUTES:
        match = pattern.match(folded)
        if match:
            # grupos de nome, recortados do texto original (com acento/caixa)
            groups = {
                key: text[origin[match.start(key)]: origin[match.end(key) - 1] + 1]
                for key in match.re.groupindex
                if match.group(key) is not None and key == "c"
            }
            return await handler(conn, match, groups)
    return None
