"""Code-enforced confirmation for irreversible / real-money tools.

The system prompt already tells the LLM to ask before charge_client,
send_payment_link_to_client, cancel_visit, deactivate_client and
deactivate_pool, but a prompt is only a request. This module makes the
confirmation a property of the tool itself, in two steps:

1. The tool calls `require_confirmation`. On the first call it only
   records a pending action in Redis (fingerprint of tool + arguments)
   and returns a `confirmation_message` for the LLM to relay.
2. On the technician's NEXT message, `process_user_reply` (called by the
   worker, before the LLM runs) marks the pending action as confirmed
   only if the text is a plain "yes". The LLM then repeats the same tool
   call; the fingerprint matches, the confirmation is consumed and the
   tool executes.

The LLM never touches the confirmed flag, so it can't skip the step.
Anything other than a plain "yes" (a "no", a correction, a new topic)
discards the pending action, and a confirmation is valid for exactly one
run.

Needs `redis`, `tenant_id` and `whatsapp_id` in `run_context.dependencies`.
"""

import json
import re
import unicodedata

PENDING_TTL_SECONDS = 600

# A reply counts as a "yes" only if EVERY token is in this vocabulary and
# there is at least one token. Anything else (even "sim, mas vence dia
# 15") is treated as not-a-confirmation: the cost of a false negative is
# one extra question, the cost of a false positive is a wrong charge.
_YES_TOKENS = frozenset(
    "sim s ss yes y confirmo confirma confirmado confirmar pode isso mesmo "
    "ok okay certo beleza blz claro positivo manda mande gera gere envia "
    "envie gerar enviar cancelar inativar cancela cancele inativa inative vai com certeza por favor pf "
    "👍 ✅ 👌 🙏".split()
)
_MAX_YES_TOKENS = 5


def _key(tenant_id: str, whatsapp_id: str) -> str:
    return f"pending_action:{tenant_id}:{whatsapp_id}"


def is_affirmative(text: str) -> bool:
    normalized = unicodedata.normalize("NFKD", text.lower())
    normalized = "".join(c for c in normalized if not unicodedata.combining(c))
    tokens = re.sub(r"[^\w\s👍✅👌🙏]", " ", normalized).split()
    return 0 < len(tokens) <= _MAX_YES_TOKENS and all(t in _YES_TOKENS for t in tokens)


def _fingerprint(action: str, params: dict) -> str:
    return json.dumps({"action": action, "params": params}, sort_keys=True, default=str)


async def process_user_reply(redis, tenant_id: str, whatsapp_id: str, text: str) -> None:
    """Called by the worker for every incoming message, before the LLM."""
    key = _key(tenant_id, whatsapp_id)
    raw = await redis.get(key)
    if raw is None:
        return
    pending = json.loads(raw)
    if pending["status"] == "pending" and is_affirmative(text):
        pending["status"] = "confirmed"
        await redis.set(key, json.dumps(pending), ex=PENDING_TTL_SECONDS)
    else:
        # Not a yes, or a confirmation the LLM didn't use in its run.
        await redis.delete(key)


async def require_confirmation(
    run_context, action: str, params: dict, summary: str
) -> dict | None:
    """Returns None when the technician already confirmed exactly this
    action (the confirmation is consumed); otherwise registers it as
    pending and returns the dict the tool must return as-is."""
    deps = run_context.dependencies
    redis = deps["redis"]
    key = _key(deps["tenant_id"], deps["whatsapp_id"])
    fingerprint = _fingerprint(action, params)

    raw = await redis.get(key)
    if raw is not None:
        pending = json.loads(raw)
        if pending["status"] == "confirmed" and pending["fingerprint"] == fingerprint:
            await redis.delete(key)
            return None

    await redis.set(
        key,
        json.dumps({"fingerprint": fingerprint, "status": "pending"}),
        ex=PENDING_TTL_SECONDS,
    )
    return {
        "awaiting_confirmation": True,
        "confirmation_message": f"{summary} Confirma?",
        "instruction": (
            "NOT executed yet. Send confirmation_message to the technician "
            "(in PT-BR) and stop. If they answer yes, call this same tool "
            "again with exactly the same arguments."
        ),
    }
