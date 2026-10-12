import asyncpg
from agno.run.base import RunContext

from confirmation import require_confirmation
from journal import (
    apply_undo,
    load_changes,
    preflight_undo,
    summarize_changes,
    tool_label,
    when_label,
)

UNDO_WINDOW_HOURS = 24
LIST_LIMIT = 15


async def undo_last_action(run_context: RunContext) -> dict:
    """Undoes the technician's most recent change made by the assistant (last 24 h): a registration, correction, cancellation, schedule or payment mark. Use for "desfaz", "errei", "foi sem querer". Shows what will be reverted and needs confirmation. Messages already sent to the client and payment links created in Stripe cannot be undone (the result says so)."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    tenant_id: str = run_context.dependencies["tenant_id"]

    action = await conn.fetchrow(
        f"""select id, tool, side_effects, undoable, created_at from agent_actions
            where tenant_id = $1 and undone_at is null and tool <> 'undo'
              and created_at > now() - interval '{UNDO_WINDOW_HOURS} hours'
            order by seq desc limit 1""",
        tenant_id,
    )
    if action is None:
        return {"error": f"não há nenhuma ação minha para desfazer nas últimas {UNDO_WINDOW_HOURS} horas"}

    label = tool_label(action["tool"])
    changes = await load_changes(conn, tenant_id, action["id"])
    lines = summarize_changes(changes)

    if not action["undoable"]:
        return {
            "error": f"não dá para desfazer o último {label}: {action['side_effects']}",
            "action": label, "changes": lines,
        }

    summary = f"Desfazer o último {label} ({when_label(action['created_at'])}): " + "; ".join(lines) + "."
    if action["side_effects"]:
        summary += f" Atenção: {action['side_effects']}."
    pending = await require_confirmation(run_context, "undo_last_action", {"action_id": str(action["id"])}, summary)
    if pending:
        return pending

    problem = await preflight_undo(conn, tenant_id, changes)
    if problem:
        return {"error": problem, "action": label}
    failure = await apply_undo(conn, tenant_id, changes)
    if failure:
        return {"error": failure, "action": label}
    await conn.execute("update agent_actions set undone_at = now() where id = $1", action["id"])
    return {
        "undone": True, "action": label, "reverted": lines,
        **({"not_undone": action["side_effects"]} if action["side_effects"] else {}),
    }


async def list_recent_actions(run_context: RunContext, days: int = 1) -> list[dict]:
    """Lists what the assistant registered or changed for the technician in the last N days (default 1, max 30), newest first, with what changed and whether it was already undone. For "o que você registrou hoje?"."""
    conn: asyncpg.Connection = run_context.dependencies["conn"]
    tenant_id: str = run_context.dependencies["tenant_id"]
    days = max(1, min(int(days), 30))
    actions = await conn.fetch(
        """select id, tool, side_effects, undoable, created_at, undone_at from agent_actions
           where tenant_id = $1 and tool <> 'undo' and created_at > now() - make_interval(days => $2)
           order by seq desc limit $3""",
        tenant_id, days, LIST_LIMIT,
    )
    result = []
    for action in actions:
        changes = await load_changes(conn, tenant_id, action["id"])
        result.append({
            "when": when_label(action["created_at"]),
            "action": tool_label(action["tool"]),
            "changes": summarize_changes(changes, limit=3),
            "undone": action["undone_at"] is not None,
            **({"note": action["side_effects"]} if action["side_effects"] else {}),
        })
    return result
