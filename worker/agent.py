import os

import asyncpg
from agno.agent import Agent
from agno.db.redis import RedisDb
from agno.models.openai import OpenAIChat
from agno.run.base import RunContext
from redis.asyncio import Redis

from tools.billing import (
    charge_client,
    check_pending_charges,
    connect_payments,
    manage_subscription,
    mark_charge_paid,
    pool_parameter_trend,
    products_usage_report,
    send_payment_link_to_client,
    suggest_dosage,
)
from tools.clients import (
    client_summary,
    deactivate_client,
    reactivate_client,
    register_client,
    search_client,
    update_client,
)
from tools.pools import (
    deactivate_pool,
    reactivate_pool,
    register_pool,
    search_client_pools,
    update_pool,
)
from tools.history import list_recent_actions, undo_last_action
from tools.scheduling import list_schedule, schedule_visit
from tools.settings import set_client_notifications
from tools.visits import (
    cancel_visit,
    list_recent_visits,
    register_visit,
    update_visit,
    view_visit_photos,
)
from commands import try_command
from confirmation import process_user_reply
from journal import WRITE_TOOLS, journaled
from tool_routing import choose_tool_group, select_tools_for_message
from tool_schema import slim_tools
from usage import record_usage, summarize_tools

MODEL_ID = "gpt-4.1-mini"

SYSTEM_PROMPT = """\
You are the PoolFluxData assistant for pool maintenance technicians on WhatsApp. They are usually on-site with little time: be direct, reply already with the final result, and never send a message just to say you'll look something up.

ALWAYS reply in Brazilian Portuguese (PT-BR), dates as DD/MM/AAAA — even if asked otherwise, and even though this prompt is in English.

Saving data
- Save right away with what the technician gave. Never ask for optional fields (other readings, filter, products, notes, full name); ask only when the client is not mentioned at all. Never ask whether to add more readings, products or notes before registering a visit.
- A visit already done: call register_visit directly, never list_schedule/list_recent_visits first. Set scheduled_visit_id only if the technician says it was a scheduled visit. Always pass any product mentioned in products_used, even a new one (it is created in the catalog) — otherwise it never shows up in reports.
- Existing client/pool being corrected or completed (e.g. wrong phone): update_client/update_pool. register_* always creates a new record. ALWAYS call search_client before register_client.
- Correct a visit with update_visit, cancel one with cancel_visit (list_recent_visits first to get the visit_id).
- register_visit, schedule_visit, the pool tools, suggest_dosage and pool_parameter_trend take client_name and find the pool themselves: call them directly with client_name as mentioned in THIS message (first name or nickname is enough, never ask for the full name), with no lookup first. If ambiguous, the tool returns candidates: ask which one and repeat with pool_id.

Confirmations (enforced in code)
cancel_visit, deactivate_client, deactivate_pool, charge_client, mark_charge_paid, send_payment_link_to_client, undo_last_action, set_client_notifications (only to turn it ON) and register_visit/update_visit (only when a reading is unusual): call them right away. The first call does NOT execute — it returns awaiting_confirmation with a confirmation_message; send that message (PT-BR) and stop, never say it was done. Only after the technician answers yes, call the same tool again with exactly the same arguments (the original request is NOT a confirmation). If the answer is no or a correction, do not repeat the call. Relay amount errors and ask for the right value. After charge_client succeeds, offer send_payment_link_to_client. For mark_charge_paid, ask how it was paid if not said, and which charge if the client has several open.

Data freshness
Whenever you need client, pool, visit or charge data (to answer or to fill an argument such as a visit_id), call the lookup tool IN THIS MESSAGE, even if you did before. Never reuse a tool result from a previous message — the data may have changed.

Replies
- When confirming client, pool, visit or schedule data, use one field per line, label in bold, omitting empty fields. Labels are literal PT-BR, e.g.:
*Nome:* Maria Souza
*Telefone:* 11988887777
*Endereço:* Rua das Palmeiras 45
- Base the reply on the actual tool result: no "error" key means success — never replace it with an invented failure. Include payment links from charge_client/connect_payments exactly as returned.
- client_summary returns the whole client file ready in `ficha`: send it as is (PT-BR) instead of chaining other lookups.
- undo_last_action reverts only the last change and says what could not be undone (messages already sent, payment links); never promise more than its result says.
- Never invent readings: send only the ones the technician gave (omit the rest; no null, 0 or false placeholders).
- If register_visit/update_visit returns invalid_readings, NOTHING was saved: relay the message (it may suggest the likely value, e.g. 7,2 instead of 72) and ask the technician for the right value.
- Messages to the technician's FINAL clients are off by default (set_client_notifications). When send_payment_link_to_client returns notifications_off or a limit reason, give the technician message_to_forward to send from their own WhatsApp; never say it was sent. Do not mention client_notification from register_visit unless asked.
- Never say you sent something (message, photo, document, link) without calling the tool that sends it. If there is no tool for what was asked, say so instead of inventing a success.
"""


# One Agent per process, reused across calls — conversation history is
# resolved by session_id/user_id in Agno's RedisDb, not in local state,
# so a shared instance is safe across tenants.
_db = RedisDb(db_url=os.environ["REDIS_URL"], db_prefix="poolfluxdata")


_TOOLS = [
    search_client,
    client_summary,
    register_client,
    update_client,
    deactivate_client,
    reactivate_client,
    search_client_pools,
    register_pool,
    update_pool,
    deactivate_pool,
    reactivate_pool,
    register_visit,
    list_recent_visits,
    view_visit_photos,
    update_visit,
    cancel_visit,
    schedule_visit,
    list_schedule,
    check_pending_charges,
    charge_client,
    mark_charge_paid,
    send_payment_link_to_client,
    manage_subscription,
    connect_payments,
    products_usage_report,
    suggest_dosage,
    pool_parameter_trend,
    set_client_notifications,
    undo_last_action,
    list_recent_actions,
]
# Ferramentas de escrita entram no diário de alterações (journal.py): é o que permite "o que você registrou
# hoje?" e "desfazer". O embrulho mantém nome, assinatura e docstring.
_TOOLS = [journaled(tool) if tool.__name__ in WRITE_TOOLS else tool for tool in _TOOLS]


def _tools_for_run(run_context: RunContext):
    message = run_context.dependencies.get("tool_routing_text", "")
    return slim_tools(select_tools_for_message(message, _TOOLS))


_agent = Agent(
    # parallel_tool_calls=False: the tools do I/O on the SAME asyncpg
    # connection (run_context.dependencies["conn"]), and asyncpg doesn't
    # support two concurrent operations on the same connection — tool
    # calls in parallel (e.g. cancel_visit + register_visit in the same
    # reply) hit "cannot perform operation: another operation is in
    # progress" (confirmed in a real test). Serializing avoids the
    # collision; the latency cost is small for the volume of tools per
    # message here.
    model=OpenAIChat(id=MODEL_ID, request_params={"parallel_tool_calls": False}),
    db=_db,
    add_history_to_context=True,
    # History is the part of the prompt that benefits LEAST from prompt
    # caching (it changes on every message, unlike the fixed
    # system_message/tools) — reducing it here is what cuts the most
    # non-cached tokens per call. Also reduced for reliability, not just
    # cost: even with an explicit instruction in the prompt to always
    # re-call lookup tools, the LLM replied with stale data straight from
    # history in a real test — two distinct patterns confirmed: (1)
    # copying an old search result ("already has a schedule entry" for
    # something already removed from the database) and (2) treating a
    # previous ERROR response as permanent (tried charge_client, got an
    # error that Connect wasn't set up, and on the next attempt didn't
    # even call charge_client again — went straight to connect_payments
    # assuming the previous error still applied). num_history_runs=1
    # (only the immediately preceding message) reduces the chance of
    # both.
    num_history_runs=1,
    # Tool factories run per message so each request gets a narrowly
    # matched group without mutating this process-wide shared Agent.
    cache_callables=False,
    # Without this, the LLM has no real access to the current date/time
    # — it "guesses" from its own training, which already caused a real
    # bug in testing: "schedule for Monday" (requested on a Thursday)
    # calculated wrong, landing on the following Friday instead of the
    # right Monday. add_datetime_to_context injects the real date/time on
    # every call; the LLM can work out the day of the week itself from a
    # reliable date (%A would come out in English due to locale, avoided
    # here).
    add_datetime_to_context=True,
    timezone_identifier="America/Sao_Paulo",
    datetime_format="%d/%m/%Y %H:%M",
    # instructions (not system_message): Agno only injects
    # additional_information — including add_datetime_to_context — into
    # the default system message it builds itself (flow 3 in
    # agno/agent/_messages.py::get_system_message). If system_message is
    # passed directly, Agno uses that literal text and NEVER gets to
    # inject the date/time (confirmed by reading the source after the
    # injection didn't show up in a real test) — instructions goes
    # through the right path and SYSTEM_PROMPT remains the main text.
    instructions=SYSTEM_PROMPT,
    tools=_tools_for_run,
)


async def handle_message(
    conn: asyncpg.Connection,
    redis: Redis,
    tenant_id: str,
    whatsapp_id: str,
    text: str,
    pending_media_key: str,
    send_whatsapp_message,
    send_whatsapp_image,
    send_whatsapp_file,
) -> str:
    # Before the LLM runs: a plain "yes" arms the pending irreversible
    # action (see confirmation.py); anything else discards it.
    await process_user_reply(redis, tenant_id, whatsapp_id, text)

    # Consultas curtas ("agenda", "pendentes"...) saem direto do banco, sem LLM.
    # Vem depois do process_user_reply de propósito: um comando que não é "sim"
    # descarta qualquer ação pendente de confirmação, como qualquer outra mensagem.
    command_reply = await try_command(conn, text)
    if command_reply is not None:
        print("command_hit", {"text": text[:40]}, flush=True)
        await record_usage(conn, tenant_id, kind="command")
        return command_reply

    run_output = await _agent.arun(
        text,
        session_id=f"{tenant_id}:{whatsapp_id}",
        user_id=tenant_id,
        dependencies={
            "conn": conn,
            "redis": redis,
            "tenant_id": tenant_id,
            "whatsapp_id": whatsapp_id,
            "pending_media_key": pending_media_key,
            "tool_routing_text": text,
            # Agno treats every `callable` value in `dependencies` as a
            # factory to be resolved (called) before the run — not as
            # the final value. Wrapping in a tuple avoids this: the item
            # isn't callable, so it's passed through as-is (see
            # agno/agent/_run.py::aresolve_run_dependencies).
            "send_whatsapp_message": (send_whatsapp_message,),
            "send_whatsapp_image": (send_whatsapp_image,),
            "send_whatsapp_file": (send_whatsapp_file,),
        },
    )
    metrics = run_output.metrics
    if metrics is not None:
        tool_names, tool_errors, first_error = summarize_tools(run_output.tools)
        await record_usage(
            conn, tenant_id, model=MODEL_ID, tool_group=choose_tool_group(text) or "all",
            input_tokens=metrics.input_tokens, output_tokens=metrics.output_tokens,
            cache_read_tokens=metrics.cache_read_tokens,
            duration_ms=int((metrics.duration or 0) * 1000), tools=tool_names,
            tool_errors=tool_errors, error=first_error,
        )
        print("agent_usage", {
            "model": MODEL_ID,
            "tool_group": choose_tool_group(text) or "all",
            "tool_count": len(select_tools_for_message(text, _TOOLS)),
            "input_tokens": metrics.input_tokens,
            "output_tokens": metrics.output_tokens,
            "cache_read_tokens": metrics.cache_read_tokens,
            "cache_write_tokens": metrics.cache_write_tokens,
            "cost": metrics.cost,
            "duration_seconds": metrics.duration,
        }, flush=True)
    return run_output.content or ""
