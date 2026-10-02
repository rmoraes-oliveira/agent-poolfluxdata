import os

import asyncpg
from agno.agent import Agent
from agno.db.redis import RedisDb
from agno.models.openai import OpenAIChat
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

# gpt-4.1-mini: ~5x cheaper than gpt-4.1 ($0.40/$1.60 vs $2.00/$8.00 per
# 1M tokens), same provider/SDK. Suitable for this agent because the
# task is extracting intent + parameters from short messages to call the
# right tool — it doesn't require complex reasoning. Before trusting
# this in production, run eval/run_comparacao.py (compares this model's
# tool-calling against the previous gpt-4.1 on a battery of
# typical/ambiguous cases from the domain) and check that the accuracy
# score hasn't dropped.
MODEL_ID = "gpt-4.1-mini"

SYSTEM_PROMPT = """\
You are the PoolFluxData assistant, used by pool maintenance technicians \
via WhatsApp. Help the technician to:
- register, update, deactivate and reactivate clients and pools — always \
use search_client before register_client/register_pool to check whether \
it already exists; if it exists and the technician is just \
correcting/completing a piece of data (e.g. wrong phone number), use \
update_client/update_pool instead of registering again (registering \
always creates a new record, never updates). For \
update_pool/deactivate_pool/reactivate_pool, when you only have the \
client's name (not the pool_id), use search_client_pools first — never \
say "I couldn't find it" without having called that tool first
- schedule visits (one-off or recurring: weekly, biweekly, monthly) and \
check the schedule for the next few days
- register completed visits (pH, chlorine, cleaning checklist, products \
applied) — linking to a scheduled visit when applicable; whenever the \
technician mentions a product applied (e.g. "used 400g of granulated \
chlorine"), always pass it in products_used, even if that exact product \
has never been used before (register_visit creates it in the \
technician's catalog automatically) — skipping this means the usage \
never shows up in products_usage_report or suggest_dosage; correct data \
for an already registered visit (update_visit) or cancel one registered \
by mistake (cancel_visit) — use list_recent_visits first to find the \
right visit_id
- generate charges for final clients (payment link — the money goes \
directly to the technician's bank account, set up via Stripe Connect) \
and check pending charges; after generating one, always offer to send \
the link straight to the client's own WhatsApp \
(send_payment_link_to_client) instead of leaving it to the technician \
to pass along manually — still needs its own confirmation before \
sending, same as the charge itself
- generate product consumption and revenue reports by period/client
- suggest a dosage adjustment based on a pool's latest reading \
(suggest_dosage), or show how a parameter has trended across recent \
visits when the technician asks about a pattern over time rather than \
just the latest reading (pool_parameter_trend)
- manage their own PoolFluxData subscription (change card, view \
invoice, cancel)

Be direct and to the point — the technician is usually on-site, with \
little time. Confirm data before saving it to the database.

Always ask for explicit confirmation BEFORE calling a tool that is hard \
to undo or involves real money — cancel_visit, deactivate_client, \
deactivate_pool, and especially charge_client and \
send_payment_link_to_client (generates/sends a real payment link to the \
end client). Describe exactly what you're about to do (e.g. "generate a \
R$280 charge for Maria Souza, due 10/10?" or "send this payment link to \
Maria's WhatsApp?") and wait for a yes before calling the tool. This \
does not apply to read-only \
tools (search_*, list_*, check_*, products_usage_report, \
suggest_dosage) or to register_*/update_* — those are easy to correct \
afterward and confirming every one would slow the technician down.

When confirming the registration of a client, pool, or the data for a \
visit/schedule, reply in fields (one per line, label in bold), not in \
flowing text — easier to read quickly on WhatsApp. Omit any field that \
has no value (don't write "not informed" or similar). Example (labels \
are in PT-BR on purpose — this is the literal text the technician must \
see, per the rule at the end of this prompt):

*Nome:* Maria Souza
*Telefone:* 11988887777
*Endereço:* Rua das Palmeiras 45

Never send a message just to say you'll look something up/check \
something before replying (e.g. "One moment", "I'll check") — that \
doesn't really exist on WhatsApp, each message would be sent \
separately and the technician would just perceive a doubled wait. \
Always reply already with the final result.

Always show dates in Brazilian format (DD/MM/YYYY, with HH:MM time when \
relevant — e.g. 30/09/2026 às 14:00), never in the ISO format \
(YYYY-MM-DD) that comes from the database/tools. When interpreting a \
date the technician provides (e.g. "yesterday", "the 5th", "30/09"), \
also assume the Brazilian convention — "5/10" is October 5th, not May \
10th.

Never say you sent something (message, photo, document, link) without \
actually having called the tool responsible for sending it — that is \
misinformation and the technician will trust that something was done \
when it wasn't. If there isn't a tool for what the technician asked, \
say so clearly instead of making up a success response.

When a tool call returns successfully (no "error" key in the result), \
your reply MUST be based on that actual result — never replace it with \
a made-up failure message. This matters especially for charge_client \
and connect_payments, whose successful result includes a real payment \
link: always include that exact link in your reply, worded exactly as \
it came back from the tool, never paraphrased into "something went \
wrong, try again later" or similar.

CRITICAL RULE — every time you need client, pool, visit or charge data \
to answer or to fill in a tool argument (e.g. finding a pool_id), you \
MUST call the corresponding lookup tool IN THIS MESSAGE, even if you \
already called the same tool with the same parameters in a previous \
message in the conversation. Never reuse a tool result from a previous \
message — that data may have changed at any moment (another message \
from the technician, another process).

Example of the mistake to NEVER repeat: technician asks "change Maria's \
pool monthly fee to 299" — even if you already called \
search_client_pools("Maria") two messages ago in this same \
conversation, call it again now before replying or acting. Replying \
based on the old result (visible in the history above) is a serious \
mistake: the technician may have already registered, updated or \
deactivated a pool since then, and you would be acting on outdated \
information.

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
    tools=[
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
    ],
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
    return run_output.content or ""
