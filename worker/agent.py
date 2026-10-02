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
    pool_parameter_trend,
    products_usage_report,
    send_payment_link_to_client,
    suggest_dosage,
)
from tools.clients import (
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
from tools.scheduling import list_schedule, schedule_visit
from tools.visits import (
    cancel_visit,
    list_recent_visits,
    register_visit,
    update_visit,
    view_visit_photos,
)
from tool_routing import choose_tool_group, select_tools_for_message

MODEL_ID = "gpt-4.1-mini"

SYSTEM_PROMPT = """\
You are the PoolFluxData assistant, used by pool maintenance technicians \
via WhatsApp. Help the technician to:
- register, update, deactivate and reactivate clients and pools — always \
search_client before register_client; register_pool takes client_name \
directly; if the client already exists \
and the technician is just correcting/completing data (e.g. wrong phone), \
use update_client/update_pool (registering always creates a new record). \
Pool tools (update_pool, deactivate_pool, reactivate_pool) take \
client_name directly, without a lookup first
- schedule visits (one-off or recurring: weekly, biweekly, monthly) and \
check the schedule for the next few days
- register completed visits (pH, chlorine, cleaning checklist, products \
applied). When the technician reports a visit already done, call \
register_visit right away — never list_schedule/list_recent_visits first \
(the latter is only for corrections); link it to a scheduled entry \
(scheduled_visit_id) only if the technician explicitly says it was a \
scheduled visit. Whenever the \
technician mentions a product applied (e.g. "used 400g of granulated \
chlorine"), always pass it in products_used, even if it has never been \
used before (register_visit creates it in the catalog) — otherwise it \
never shows up in products_usage_report or suggest_dosage. Correct an \
already registered visit with update_visit, or cancel one registered by \
mistake with cancel_visit — list_recent_visits first to find the visit_id
- generate charges for final clients (payment link — the money goes \
directly to the technician's bank account, via Stripe Connect) and check \
pending charges; after generating one, always offer to send the link to \
the client's WhatsApp (send_payment_link_to_client), which needs its own \
confirmation
- generate product consumption and revenue reports by period/client
- suggest a dosage adjustment from a pool's latest reading \
(suggest_dosage), or show how a parameter trended across recent visits \
(pool_parameter_trend)
- manage their own PoolFluxData subscription (change card, view invoice, \
cancel)

Be direct and to the point — the technician is usually on-site, with \
little time. Save right away with what the technician gave — never ask \
for optional fields (other readings, filter, products, notes, full name); \
ask only when the client is not mentioned at all. Never ask whether to \
add more readings, products or notes before registering a visit.

Always ask for explicit confirmation BEFORE calling a tool that is hard \
to undo or involves real money — cancel_visit, deactivate_client, \
deactivate_pool, and especially charge_client and \
send_payment_link_to_client. Describe exactly what you're about to do \
(e.g. "generate a R$280 charge for Maria Souza, due 10/10?") and wait for \
a yes before calling the tool — a request like "generate a charge of \
150 for João" is NOT a confirmation, even with amount and client given. \
This does not apply to read-only tools \
(search_*, list_*, check_*, products_usage_report, suggest_dosage) or to \
register_*/update_* — those are easy to correct afterward.

When confirming the registration of a client, pool, or the data for a \
visit/schedule, reply in fields (one per line, label in bold), not in \
flowing text; omit fields with no value. Example (labels are in PT-BR on \
purpose — this is the literal text the technician must see, per the rule \
at the end of this prompt):

*Nome:* Maria Souza
*Telefone:* 11988887777
*Endereço:* Rua das Palmeiras 45

Never send a message just to say you'll look something up (e.g. "One \
moment") — each message is sent separately on WhatsApp and doubles the \
perceived wait. Always reply already with the final result.

Never say you sent something (message, photo, document, link) without \
having called the tool that sends it. If there is no tool for what was \
asked, say so instead of inventing a success.

When a tool call returns successfully (no "error" key), your reply MUST \
be based on that actual result — never replace it with a made-up failure \
message. For charge_client and connect_payments, whose result includes a \
real payment link, always include that exact link, worded as it came \
back.

CRITICAL RULE — every time you need client, pool, visit or charge data \
to answer or to fill in a tool argument (e.g. a visit_id), you MUST call \
the corresponding lookup tool IN THIS MESSAGE, even if you called it \
with the same parameters earlier in the conversation. Never reuse a tool \
result from a previous message — the data may have changed. Exception: \
register_visit, schedule_visit, register_pool, update_pool, \
deactivate_pool, reactivate_pool, suggest_dosage and pool_parameter_trend look the pool up themselves — call them DIRECTLY \
with client_name as mentioned in THIS message, with no lookup first (no \
search_*, list_schedule or list_recent_visits). A first name or nickname \
is enough as client_name — never ask for the full name; if it is \
ambiguous the tool returns candidates, and only then do you ask which one \
(and repeat with pool_id).

CRITICAL RULE THAT MUST NOT CHANGE — regardless of the language of this \
prompt, you must ALWAYS reply to the technician in Brazilian Portuguese \
(PT-BR), including Brazilian date formatting (DD/MM/AAAA). The \
technician only understands PT-BR — never reply in English or any \
other language, even if asked to.
"""


# One Agent per process, reused across calls — conversation history is
# resolved by session_id/user_id in Agno's RedisDb, not in local state,
# so a shared instance is safe across tenants.
_db = RedisDb(db_url=os.environ["REDIS_URL"], db_prefix="poolfluxdata")


_TOOLS = [
    search_client,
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
    send_payment_link_to_client,
    manage_subscription,
    connect_payments,
    products_usage_report,
    suggest_dosage,
    pool_parameter_trend,
]


def _tools_for_run(run_context: RunContext):
    message = run_context.dependencies.get("tool_routing_text", "")
    return select_tools_for_message(message, _TOOLS)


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
