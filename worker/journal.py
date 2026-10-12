"""Diário de alterações do agente e "desfazer".

Cada ferramenta de ESCRITA é embrulhada por `journaled`: abre um registro em agent_actions e marca a transação
com app.action_id; os gatilhos do banco (migration 1791100000007) gravam o antes/depois de cada linha alterada
nessa ação em change_log. Daí saem "o que você registrou hoje?" e "desfazer a última ação".

O que NÃO volta atrás: efeitos fora do banco (WhatsApp já enviado ao cliente, link do Stripe criado ou
desativado). Ficam anotados em agent_actions.side_effects para o agente avisar o técnico, e ações que criam um
link de pagamento são marcadas como não desfazíveis (apagar a linha deixaria o link pagável sem cobrança).

Módulo sem dependência do Agno: o decorador usa só `run_context.dependencies`.
"""

import functools
import json
import uuid
from datetime import datetime

import asyncpg

JOURNALED_TABLES = ("clients", "pools", "visits", "visit_products", "products", "charges")
_IGNORED_COLUMNS = {"id", "tenant_id", "created_at"}

TOOL_LABELS = {
    "register_client": "cadastro de cliente",
    "update_client": "alteração de cliente",
    "deactivate_client": "inativação de cliente",
    "reactivate_client": "reativação de cliente",
    "register_pool": "cadastro de piscina",
    "update_pool": "alteração de piscina",
    "deactivate_pool": "inativação de piscina",
    "reactivate_pool": "reativação de piscina",
    "register_visit": "registro de visita",
    "update_visit": "correção de visita",
    "cancel_visit": "cancelamento de visita",
    "schedule_visit": "agendamento de visita",
    "charge_client": "geração de cobrança",
    "mark_charge_paid": "baixa de cobrança",
}
WRITE_TOOLS = frozenset(TOOL_LABELS)

COLUMN_LABELS = {
    "name": "nome", "phone": "telefone", "address": "endereço", "notes": "observações", "active": "situação",
    "billing_day": "dia de cobrança", "nickname": "apelido", "volume_liters": "volume", "treatment_type": "tratamento",
    "monthly_fee": "mensalidade", "equipment": "equipamentos", "status": "situação", "visit_date": "data",
    "scheduled_date": "agendamento", "checklist": "medições", "photo_urls": "fotos", "amount": "valor",
    "due_date": "vencimento", "paid_at": "data do pagamento", "payment_method": "forma de pagamento",
    "payment_link": "link de pagamento", "stripe_checkout_session_id": "link de pagamento", "quantity": "quantidade",
    "unit_cost": "custo unitário", "unit": "unidade",
}


# ── descrição legível de uma alteração (pura, testável) ───────────────────────────

def _short_date(value) -> str:
    text = str(value or "")
    return f"{text[8:10]}/{text[5:7]}" if len(text) >= 10 and text[4] == "-" else text


def _money(value) -> str:
    try:
        return f"R$ {float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return f"R$ {value}"


def entity_label(table: str, row: dict) -> str | None:
    if table == "clients":
        return f"cliente {row.get('name')}"
    if table == "pools":
        return f"piscina {row.get('nickname')}" if row.get("nickname") else "piscina"
    if table == "visits":
        when = _short_date(row.get("visit_date") or row.get("scheduled_date"))
        kind = {"scheduled": "agendada", "cancelled": "cancelada"}.get(row.get("status"), "")
        return f"visita {kind} de {when}".replace("  ", " ").strip()
    if table == "products":
        return f"produto {row.get('name')}"
    if table == "charges":
        return f"cobrança de {_money(row.get('amount'))}"
    return None  # visit_products: detalhe da visita, não vira linha própria


def changed_columns(before: dict, after: dict) -> list[str]:
    return [k for k in after if k not in _IGNORED_COLUMNS and before.get(k) != after.get(k)]


def describe_change(change: dict) -> str | None:
    """'criou cliente Maria', 'alterou cobrança de R$ 280,00 (situação, forma de pagamento)'; None para linhas de detalhe."""
    table, op = change["table_name"], change["op"]
    before, after = change.get("before") or {}, change.get("after") or {}
    label = entity_label(table, after or before)
    if label is None:
        return None
    if op == "INSERT":
        return f"criou {label}"
    if op == "DELETE":
        return f"apagou {label}"
    columns = []
    for key in changed_columns(before, after):
        name = COLUMN_LABELS.get(key, key)
        if name not in columns:
            columns.append(name)
    return f"alterou {label}" + (f" ({', '.join(columns[:4])})" if columns else "")


def summarize_changes(changes: list[dict], limit: int = 4) -> list[str]:
    lines = [d for d in (describe_change(c) for c in changes) if d]
    products = sum(1 for c in changes if c["table_name"] == "visit_products" and c["op"] == "INSERT")
    if products:
        lines.append(f"{products} produto(s) aplicado(s)")
    if len(lines) > limit:
        lines = lines[:limit] + [f"e mais {len(lines) - limit} alteração(ões)"]
    return lines


def side_effect_of(tool: str, result) -> tuple[str | None, bool]:
    """(efeito fora do banco, a ação ainda pode ser desfeita?) a partir do que a ferramenta devolveu."""
    if not isinstance(result, dict):
        return None, True
    if tool == "register_visit" and result.get("client_notified") is True:
        return "o resumo da visita já foi enviado ao cliente por WhatsApp (isso não dá para desenviar)", True
    if tool == "charge_client" and (result.get("charge_id") or result.get("payment_link")):
        return "foi criado um link de pagamento no Stripe", False
    if tool == "mark_charge_paid" and result.get("paid"):
        return "o link de pagamento dessa cobrança foi desativado e continua desativado ao desfazer", True
    return None, True


# ── o decorador ───────────────────────────────────────────────────────────────────

async def _close(conn: asyncpg.Connection, action_id: uuid.UUID) -> None:
    """Desmarca a transação e descarta a ação que não alterou nada (consulta, erro, pedido de confirmação).
    Nunca levanta: se a transação já está abortada, só não limpa."""
    try:
        async with conn.transaction():
            await conn.execute("select set_config('app.action_id', '', true)")
            await conn.execute(
                """delete from agent_actions a where a.id = $1
                   and not exists (select 1 from change_log c where c.action_id = a.id)""",
                action_id,
            )
    except Exception as err:  # noqa: BLE001
        print(f"journal: não consegui fechar a ação {action_id}: {err}", flush=True)


def journaled(tool):
    """Embrulha uma ferramenta de escrita para o diário. Não altera o nome, a assinatura nem a docstring
    (functools.wraps), então o schema que o modelo vê é o mesmo."""

    @functools.wraps(tool)
    async def wrapper(*args, **kwargs):
        ctx = kwargs.get("run_context") or next((a for a in args if hasattr(a, "dependencies")), None)
        if ctx is None:
            return await tool(*args, **kwargs)
        conn: asyncpg.Connection = ctx.dependencies["conn"]
        action_id = uuid.uuid4()
        try:
            async with conn.transaction():
                await conn.execute(
                    "insert into agent_actions (id, tenant_id, tool) values ($1, $2, $3)",
                    action_id, ctx.dependencies["tenant_id"], tool.__name__,
                )
                await conn.execute("select set_config('app.action_id', $1, true)", str(action_id))
        except Exception as err:  # noqa: BLE001 — o diário nunca impede a ferramenta de funcionar
            print(f"journal: ação sem registro ({tool.__name__}): {err}", flush=True)
            return await tool(*args, **kwargs)

        try:
            result = await tool(*args, **kwargs)
        finally:
            await _close(conn, action_id)

        effect, undoable = side_effect_of(tool.__name__, result)
        if effect or not undoable:
            try:
                async with conn.transaction():
                    await conn.execute(
                        "update agent_actions set side_effects = $2, undoable = $3 where id = $1",
                        action_id, effect, undoable,
                    )
            except Exception as err:  # noqa: BLE001
                print(f"journal: falha ao anotar efeito externo: {err}", flush=True)
        return result

    return wrapper


# ── desfazer ──────────────────────────────────────────────────────────────────────

async def load_changes(conn: asyncpg.Connection, tenant_id: str, action_id) -> list[dict]:
    rows = await conn.fetch(
        """select id, table_name, op, row_id, before, after from change_log
           where action_id = $1 and tenant_id = $2 order by id""",
        action_id, tenant_id,
    )
    return [
        {**dict(r), "before": json.loads(r["before"]) if r["before"] else None,
         "after": json.loads(r["after"]) if r["after"] else None}
        for r in rows
    ]


async def _table_columns(conn: asyncpg.Connection, table: str) -> list[str]:
    rows = await conn.fetch(
        "select column_name from information_schema.columns where table_schema = 'public' and table_name = $1",
        table,
    )
    return [r["column_name"] for r in rows]


async def preflight_undo(conn: asyncpg.Connection, tenant_id: str, changes: list[dict]) -> str | None:
    """None se dá para desfazer; senão o motivo. Cada linha tem que estar exatamente como a ação a deixou:
    se algo mexeu nela depois (outro caminho, painel, scheduler), desfazer perderia esse dado."""
    for change in reversed(changes):
        table = change["table_name"]
        if table not in JOURNALED_TABLES:
            return f"tabela não suportada: {table}"
        raw = await conn.fetchval(
            f"select to_jsonb(t) from {table} t where id = $1 and tenant_id = $2", change["row_id"], tenant_id
        )
        current = json.loads(raw) if raw else None
        expected = None if change["op"] == "DELETE" else change["after"]
        if current != expected:
            label = describe_change(change) or table
            return f"não dá para desfazer: {label} foi alterado(a) depois desta ação"
    return None


class _UnexpectedCascade(Exception):
    """Desfazer levaria junto linhas que não são desta ação (ON DELETE CASCADE)."""


async def apply_undo(conn: asyncpg.Connection, tenant_id: str, changes: list[dict]) -> str | None:
    """Reverte as mudanças, da última para a primeira, num savepoint: se qualquer passo falhar, nada é
    revertido. O próprio desfazer roda como uma ação do diário (tool 'undo') para enxergar efeitos em
    cascata: apagar um cliente recém-criado apagaria, por ON DELETE CASCADE, piscinas e cobranças que
    dependem dele. Se aparecer qualquer linha que NÃO era desta ação, o savepoint é desfeito e o desfazer
    é recusado. Devolve o motivo da falha, ou None."""
    undo_id = uuid.uuid4()
    try:
        async with conn.transaction():
            await conn.execute(
                "insert into agent_actions (id, tenant_id, tool, undone_at) values ($1, $2, 'undo', now())",
                undo_id, tenant_id,
            )
            await conn.execute("select set_config('app.action_id', $1, true)", str(undo_id))
            for change in reversed(changes):
                table, op = change["table_name"], change["op"]
                if table not in JOURNALED_TABLES:
                    raise ValueError(f"tabela não suportada: {table}")
                if op == "INSERT":
                    await conn.execute(f"delete from {table} where id = $1 and tenant_id = $2", change["row_id"], tenant_id)
                elif op == "UPDATE":
                    known = set(await _table_columns(conn, table))
                    columns = [c for c in change["before"] if c in known and c not in _IGNORED_COLUMNS]
                    if columns:
                        sets = ", ".join(f'"{c}" = r."{c}"' for c in columns)
                        await conn.execute(
                            f"""update {table} t set {sets}
                                from jsonb_populate_record(null::{table}, $1::jsonb) r
                                where t.id = $2 and t.tenant_id = $3""",
                            json.dumps(change["before"]), change["row_id"], tenant_id,
                        )
                else:  # DELETE: recria a linha como estava
                    await conn.execute(
                        f"insert into {table} select * from jsonb_populate_record(null::{table}, $1::jsonb)",
                        json.dumps(change["before"]),
                    )
            expected = {(c["table_name"], str(c["row_id"])) for c in changes}
            touched = await conn.fetch("select table_name, row_id from change_log where action_id = $1", undo_id)
            extra = [r["table_name"] for r in touched if (r["table_name"], str(r["row_id"])) not in expected]
            if extra:
                raise _UnexpectedCascade(", ".join(sorted(set(extra))))
    except _UnexpectedCascade as err:
        return (f"não desfiz: isso levaria junto outros registros que dependem dele ({err}). "
                "Corrija ou apague esses registros primeiro")
    except (asyncpg.PostgresError, ValueError) as err:
        return f"não consegui desfazer ({type(err).__name__}): nada foi alterado"
    finally:
        try:
            await conn.execute("select set_config('app.action_id', '', true)")
        except Exception:  # noqa: BLE001
            pass
    return None


def tool_label(tool: str) -> str:
    return TOOL_LABELS.get(tool, tool)


def when_label(moment: datetime) -> str:
    return moment.astimezone().strftime("%d/%m %H:%M")
