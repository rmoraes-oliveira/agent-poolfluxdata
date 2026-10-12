"""Tools-espiãs com schema e descrições das ferramentas de produção.

RunContext é injetado pelo Agno e não aparece nos argumentos visíveis ao
modelo. Estas implementações só registram chamadas e devolvem fixtures.
"""

CALL_LOG: list[dict] = []


def _record(name: str, args: dict, result):
    CALL_LOG.append({"tool": name, "args": args})
    return result


async def search_client(name: str, include_inactive: bool = False) -> list[dict]:
    """Search for a client by name (partial match, case-insensitive). By
    default only returns active clients — pass include_inactive=true if
    the technician explicitly asks for an old/deactivated client."""
    args = {"name": name, "include_inactive": include_inactive}
    known = ("joão", "joao", "maria", "pedro", "ana")
    if not any(part in name.casefold() for part in known):
        return _record("search_client", args, [])
    return _record("search_client", args, [{
        "id": f"client-{name.casefold().replace(' ', '-')}", "name": name,
        "phone": "5511999999999", "address": "Rua de teste, 1",
        "billing_day": 10, "active": not include_inactive,
    }])


async def register_client(name: str, phone: str | None = None,
                          address: str | None = None, notes: str | None = None,
                          billing_day: int | None = None) -> dict:
    """Registers a new client (pool owner). Check search_client first to avoid
    duplicates; register the pool afterwards.

    billing_day (1-28) is the monthly charge day, shared by all the client's
    pools. Optional; ask the technician if they want to set it now."""
    args = {"name": name, "phone": phone, "address": address,
            "notes": notes, "billing_day": billing_day}
    return _record("register_client", args, {"client_id": "client-new", "name": name})


async def update_client(client_id: str, name: str | None = None,
                        phone: str | None = None, address: str | None = None,
                        notes: str | None = None,
                        billing_day: int | None = None) -> dict:
    """Updates an ACTIVE client (search_client first for the client_id). Only
    the fields provided are changed."""
    args = {"client_id": client_id, "name": name, "phone": phone,
            "address": address, "notes": notes, "billing_day": billing_day}
    return _record("update_client", args, {"client_id": client_id, "name": name})


async def deactivate_client(client_id: str) -> dict:
    """Deactivates a client (history preserved; stops appearing in searches).
    Confirm first; usually also deactivates their pools (ask)."""
    return _record("deactivate_client", {"client_id": client_id},
                   {"client_id": client_id, "status": "inativado"})


async def reactivate_client(client_id: str) -> dict:
    """Reactivates a deactivated client. Use search_client with
    include_inactive=true to find the client_id."""
    return _record("reactivate_client", {"client_id": client_id},
                   {"client_id": client_id, "status": "reativado"})


async def search_client_pools(client_name: str | None = None,
                              client_id: str | None = None,
                              include_inactive: bool = False) -> list[dict]:
    """Lists a client's pools (by client name, partial match, or client_id).
    Use to show a client's pools. NOT needed before register_visit,
    schedule_visit or the pool update/deactivate/reactivate tools (they
    resolve the pool from client_name). Only active pools by default."""
    args = {"client_name": client_name, "client_id": client_id,
            "include_inactive": include_inactive}
    name = client_name or "cliente de teste"
    result = [{"pool_id": f"pool-{name.casefold().replace(' ', '-')}",
               "nickname": "Piscina principal", "volume_liters": 30000,
               "monthly_fee": 250, "active": not include_inactive,
               "client": name, "billing_day": 10}]
    return _record("search_client_pools", args, result)


async def register_pool(client_name: str | None = None,
                        client_id: str | None = None,
                        nickname: str | None = None,
                        volume_liters: float | None = None,
                        treatment_type: str | None = None,
                        monthly_fee: float | None = None) -> dict:
    """Registers a pool for an existing client. Pass client_name (as mentioned
    NOW) — the client is resolved automatically; if several match you get
    candidates back, then repeat with client_id. For a client just created
    with register_client, use the returned client_id.

    monthly_fee is optional, but without it (and the client's billing_day)
    the pool won't enter automatic monthly billing — ask the technician if
    they want to set it now. billing_day belongs to the client, not the pool."""
    args = {"client_name": client_name, "client_id": client_id,
            "nickname": nickname, "volume_liters": volume_liters, "treatment_type": treatment_type,
            "monthly_fee": monthly_fee}
    return _record("register_pool", args, {"pool_id": "pool-new", "nickname": nickname})


async def update_pool(client_name: str | None = None, pool_id: str | None = None,
                      nickname: str | None = None,
                      volume_liters: float | None = None,
                      treatment_type: str | None = None,
                      monthly_fee: float | None = None) -> dict:
    """Updates an ACTIVE pool. Pass client_name (as mentioned NOW) — the pool
    is resolved automatically; if several match you get candidates back,
    then repeat with pool_id. Only the fields provided are changed. To
    change the billing day use update_client (it belongs to the client)."""
    args = {"client_name": client_name, "pool_id": pool_id, "nickname": nickname,
            "volume_liters": volume_liters, "treatment_type": treatment_type,
            "monthly_fee": monthly_fee}
    return _record("update_pool", args, {"pool_id": pool_id, "nickname": nickname,
                                        "monthly_fee": monthly_fee})


async def deactivate_pool(client_name: str | None = None,
                          pool_id: str | None = None) -> dict:
    """Deactivates a pool (history preserved; stops appearing in searches and
    schedule, and leaves automatic monthly billing). Pass client_name (as mentioned NOW) — the
    pool is resolved automatically; if several match you get candidates
    back, then repeat with pool_id."""
    return _record("deactivate_pool", {"client_name": client_name, "pool_id": pool_id},
                   {"pool_id": pool_id, "status": "inativada"})


async def reactivate_pool(client_name: str | None = None,
                          pool_id: str | None = None) -> dict:
    """Reactivates a deactivated pool (back in searches, schedule and
    automatic monthly billing if monthly_fee and the client's billing_day
    are set). Pass client_name (as mentioned NOW) — the
    pool is resolved automatically; if several match you get candidates
    back, then repeat with pool_id."""
    return _record("reactivate_pool", {"client_name": client_name, "pool_id": pool_id},
                   {"pool_id": pool_id, "status": "reativada"})


async def register_visit(client_name: str | None = None, pool_id: str | None = None,
                         checklist: dict | None = None,
                         notes: str | None = None,
                         scheduled_visit_id: str | None = None,
                         visit_date_override: str | None = None,
                         products_used: list[dict] | None = None) -> dict:
    """Registers a maintenance visit. Pass client_name (as mentioned NOW) —
    the pool is resolved automatically; if several match you get candidates
    back, then repeat with pool_id. No lookup needed first. Default date:
    now; use visit_date_override (ISO 8601) only for an explicitly mentioned
    past day. scheduled_visit_id completes an existing schedule entry
    (only if the technician says it was scheduled; omit otherwise, never
    look it up first). products_used:
    [{"nome":..., "quantidade":..., "unidade":...}].

    checklist keys MUST be exactly "ph", "cloro_livre", "alcalinidade"
    (numbers) and "limpeza_filtro" (boolean) — never synonyms like "cloro";
    other keys are ignored by suggest_dosage/pool_parameter_trend.

    Pending photos/docs attach automatically; the client gets a WhatsApp
    summary if they have a phone on file."""
    args = {"client_name": client_name, "pool_id": pool_id,
            "checklist": checklist, "notes": notes,
            "scheduled_visit_id": scheduled_visit_id,
            "visit_date_override": visit_date_override,
            "products_used": products_used}
    return _record("register_visit", args, {"visit_id": "visit-new"})


async def list_recent_visits(pool_nickname_or_client: str | None = None,
                             days: int = 30) -> list[dict]:
    """Lists recently completed visits (default last 30 days), newest first.
    Use to find the visit_id before update_visit/cancel_visit/
    view_visit_photos. Filter by pool_nickname_or_client (partial match)."""
    args = {"pool_nickname_or_client": pool_nickname_or_client, "days": days}
    rows = [{"visit_id": "visit-1", "visit_date": "2026-09-30T10:00:00",
             "checklist": {"ph": 7.2}, "notes": None,
             "pool": "Piscina principal", "client": pool_nickname_or_client or "João"}]
    return _record("list_recent_visits", args, rows)


async def view_visit_photos(visit_id: str) -> dict:
    """Resends to the technician, via WhatsApp, the attachments of a
    registered visit (list_recent_visits first for the visit_id). The ONLY
    way to show past attachments — never claim they were sent without
    calling this."""
    return _record("view_visit_photos", {"visit_id": visit_id},
                   {"visit_id": visit_id, "attachments_sent": 1})


async def update_visit(visit_id: str, visit_date: str | None = None,
                       checklist: dict | None = None,
                       notes: str | None = None) -> dict:
    """Corrects an already registered visit (list_recent_visits first for the
    visit_id). Only the fields provided are changed. Doesn't notify the
    final client again."""
    args = {"visit_id": visit_id, "visit_date": visit_date,
            "checklist": checklist, "notes": notes}
    return _record("update_visit", args, {"visit_id": visit_id})


async def cancel_visit(visit_id: str) -> dict:
    """Cancels a visit registered by mistake (marked cancelled, history kept;
    removed from schedule and reports). list_recent_visits first to confirm
    the visit_id."""
    return _record("cancel_visit", {"visit_id": visit_id},
                   {"visit_id": visit_id, "status": "cancelada"})


async def schedule_visit(scheduled_date: str, client_name: str | None = None,
                         pool_id: str | None = None,
                         recurrence_type: str | None = None) -> dict:
    """Schedules a future visit. Pass client_name (as mentioned NOW) — the
    pool is resolved automatically; if several match you get candidates
    back, then repeat with pool_id. No lookup needed first. scheduled_date
    ("2026-10-15T14:00:00" or "2026-10-15" for all-day). With
    recurrence_type ("weekly", "biweekly" or "monthly") the next occurrences
    are generated automatically."""
    args = {"client_name": client_name, "pool_id": pool_id,
            "scheduled_date": scheduled_date,
            "recurrence_type": recurrence_type}
    return _record("schedule_visit", args, {"visit_id": "visit-scheduled",
                                             "scheduled_date": scheduled_date})


async def list_schedule(days: int = 7) -> list[dict]:
    """Lists scheduled (not yet completed) visits for the next N days
    (default 7), ordered by date. Use so the technician knows which
    pools to visit on each day."""
    return _record("list_schedule", {"days": days}, [])


async def check_pending_charges(client_name: str | None = None) -> list[dict]:
    """Lists pending AND overdue (due_date passed) charges, optionally by
    client. Mention the overdue distinction — it's more urgent."""
    return _record("check_pending_charges", {"client_name": client_name}, [])


async def charge_client(client_id: str, client_name: str, amount: float,
                        due_date: str | None = None,
                        pool_id: str | None = None) -> dict:
    """Generates a charge for a final client (real money — payment link on the
    technician's Connect account). Use connect_payments first if receiving
    isn't set up. client_name must be the name as mentioned NOW (not copied
    from history) — validated against client_id. due_date optional: falls
    back to the client's billing_day. On success, offer
    send_payment_link_to_client (with its own confirmation)."""
    args = {"client_id": client_id, "client_name": client_name,
            "amount": amount, "due_date": due_date, "pool_id": pool_id}
    # Como a tool real (require_confirmation): a 1ª chamada NÃO gera a cobrança,
    # devolve a pergunta que o modelo deve repassar ao técnico.
    return _record("charge_client", args, {
        "awaiting_confirmation": True,
        "confirmation_message": (
            f"Gerar uma cobrança de R$ {float(amount):.2f} para {client_name}. Confirma?"),
        "instruction": (
            "NOT executed yet. Send confirmation_message to the technician "
            "(in PT-BR) and stop. If they answer yes, call this same tool "
            "again with exactly the same arguments."),
    })


async def send_payment_link_to_client(charge_id: str) -> dict:
    """Sends the payment link of an already generated charge to the final
    client's own WhatsApp. Only after charge_client succeeded and the
    technician confirmed. Errors if the client has no phone on file (then
    the technician must pass the link along)."""
    return _record("send_payment_link_to_client", {"charge_id": charge_id},
                   {"sent": True, "client_name": "João"})


async def mark_charge_paid(client_name: str, payment_method: str,
                           charge_id: str | None = None) -> dict:
    """Marks a charge as PAID when the final client paid outside the payment
    link (pix, dinheiro, transferencia, cartao, outro). client_name = name as
    mentioned NOW; payment_method = how it was paid — ask if not said. If the
    client has more than one open charge the result lists them: ask which, then
    call again with charge_id. Needs the technician's confirmation. Also
    disables the payment link so the client can't pay twice."""
    return _record("mark_charge_paid",
                   {"client_name": client_name, "payment_method": payment_method,
                    "charge_id": charge_id},
                   {"awaiting_confirmation": True,
                    "confirmation_message": "Marcar como paga? Confirma?"})


async def manage_subscription() -> dict:
    """Generates a link for the technician to manage their own
    PoolFluxData subscription (change card, view invoices, cancel). Use
    when the technician asks to see/change/cancel the subscription,
    change payment method, or ask for the invoice/receipt."""
    return _record("manage_subscription", {}, {"link": "https://example.test/portal"})


async def connect_payments() -> dict:
    """Generates a link for the technician to set up receiving payments from
    final clients (Stripe Connect). Use when they ask how to receive payment,
    or before charge_client if receiving isn't set up. Stripe approval
    arrives later via WhatsApp."""
    return _record("connect_payments", {}, {"link": "https://example.test/connect"})


async def products_usage_report(days: int = 30,
                                client_name: str | None = None) -> dict:
    """Report of product consumption and revenue received in the last N days
    (default 30), optionally by client. Use for period summaries, product
    spent or revenue questions."""
    result = {"period_days": days, "visits_completed": 0,
              "products_consumption": [], "revenue_received": 0.0,
              "charges_paid": 0}
    return _record("products_usage_report", {"days": days,
                                             "client_name": client_name}, result)


async def pool_parameter_trend(client_name: str | None = None,
                               pool_id: str | None = None,
                               visit_count: int = 5) -> dict:
    """Shows how a pool's parameters (pH, chlorine, alkalinity) changed across
    its last N completed visits (default 5). Pass client_name (as mentioned
    NOW) — the pool is resolved automatically; if several match you get
    candidates back, then repeat with pool_id. Use for trend questions over
    time; suggest_dosage only looks at the latest reading."""
    return _record("pool_parameter_trend", {
        "client_name": client_name, "pool_id": pool_id, "visit_count": visit_count,
    }, {"visits_analyzed": visit_count, "parameter_trends": {}})


async def suggest_dosage(client_name: str | None = None,
                         pool_id: str | None = None) -> dict:
    """Suggests a product adjustment for a pool, based on the last reading and
    the average of recent consumption. Pass client_name (as mentioned NOW) —
    the pool is resolved automatically; if several match you get candidates
    back, then repeat with pool_id. Use for dosage tips or when asked if the
    pool's parameters are good."""
    return _record("suggest_dosage", {"client_name": client_name, "pool_id": pool_id}, {
        "last_reading": {"ph": 7.2}, "parameters_out_of_range": {},
        "average_products_per_visit": [],
    })


async def set_client_notifications(enabled: bool | None = None) -> dict:
    """(docstring sincronizada com a tool real)"""
    if enabled:
        return _record("set_client_notifications", {"enabled": enabled}, {
            "awaiting_confirmation": True,
            "confirmation_message": "Ativar o envio automático de mensagens do assistente para os "
                                    "SEUS clientes. Confirma?"})
    return _record("set_client_notifications", {"enabled": enabled},
                   {"notify_clients": False, "changed": enabled is not None})


async def client_summary(client_name: str | None = None, client_id: str | None = None) -> dict:
    """(docstring sincronizada com a tool real)"""
    return _record("client_summary", {"client_name": client_name, "client_id": client_id},
                   {"ficha": "👤 *Maria Souza*\n🏊 *Piscinas*\n• Casa — 30.000 L\n💳 Em aberto: R$ 280,00"})


async def undo_last_action() -> dict:
    """(docstring sincronizada com a tool real)"""
    return _record("undo_last_action", {}, {
        "awaiting_confirmation": True,
        "confirmation_message": "Desfazer o último registro de visita: criou visita de 12/10. Confirma?"})


async def list_recent_actions(days: int = 1) -> list[dict]:
    """(docstring sincronizada com a tool real)"""
    return _record("list_recent_actions", {"days": days}, [
        {"when": "12/10 09:30", "action": "registro de visita", "changes": ["criou visita de 12/10"], "undone": False}])


ALL_TOOLS = [
    search_client, register_client, update_client, deactivate_client,
    reactivate_client, search_client_pools, register_pool, update_pool,
    deactivate_pool, reactivate_pool, register_visit, list_recent_visits,
    view_visit_photos, update_visit, cancel_visit, schedule_visit,
    list_schedule, check_pending_charges, charge_client, mark_charge_paid,
    send_payment_link_to_client, manage_subscription, connect_payments,
    products_usage_report, suggest_dosage, pool_parameter_trend, set_client_notifications,
    client_summary, undo_last_action, list_recent_actions,
]


def _sync_with_real_tools():
    """Docstrings e assinaturas das spies vêm das tools reais (worker/tools/):
    o que o modelo enxerga no eval é exatamente o que vai para produção. Antes
    elas eram cópias manuais e divergiam (ex.: schedule_visit). Se um parâmetro
    mudar na tool real, falha aqui em vez de medir contra um schema velho."""
    import importlib
    import inspect

    modules = [importlib.import_module(f"tools.{m}")
               for m in ("clients", "pools", "visits", "scheduling", "billing", "settings", "history")]
    for spy in ALL_TOOLS:
        real = next((getattr(m, spy.__name__) for m in modules if hasattr(m, spy.__name__)), None)
        if real is None:
            raise RuntimeError(f"tool real não encontrada para a spy {spy.__name__}")
        real_params = [p for p in inspect.signature(real).parameters if p != "run_context"]
        spy_params = list(inspect.signature(spy).parameters)
        if real_params != spy_params:
            raise RuntimeError(
                f"{spy.__name__}: parâmetros divergem — real {real_params} vs spy {spy_params}")
        spy.__doc__ = real.__doc__


_sync_with_real_tools()
