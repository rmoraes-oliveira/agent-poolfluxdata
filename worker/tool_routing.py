import re
import unicodedata
from collections.abc import Callable, Sequence


TOOL_GROUPS = {
    "client_pool": frozenset({
        "search_client",
        "register_client",
        "update_client",
        "deactivate_client",
        "reactivate_client",
        "register_pool",
        "update_pool",
        "deactivate_pool",
        "reactivate_pool",
        "set_client_notifications",
        "client_summary",
    }),
    "visits": frozenset({
        "register_visit",
        "list_recent_visits",
        "view_visit_photos",
        "update_visit",
        "cancel_visit",
        "schedule_visit",
        "list_schedule",
    }),
    "history": frozenset({
        "undo_last_action",
        "list_recent_actions",
    }),
    "billing": frozenset({
        "search_client",
        "search_client_pools",
        "check_pending_charges",
        "charge_client",
        "mark_charge_paid",
        "send_payment_link_to_client",
        "manage_subscription",
        "connect_payments",
    }),
    "analytics": frozenset({
        "products_usage_report",
        "suggest_dosage",
        "pool_parameter_trend",
    }),
}

_INTENT_TERMS = {
    "client_pool": (
        "novo cliente", "cliente novo", "cadastrar cliente", "cadastra cliente",
        "telefone", "endereco", "mensalidade", "volume", "tratamento",
        "atualiza o cadastro", "atualize o cadastro", "inativa cliente",
        "desativa cliente", "reativa cliente", "nova piscina",
        "cadastrar piscina", "cadastra uma piscina",
        "ficha", "resumo do cliente", "resumo da cliente", "situacao do cliente",
        "notificacao", "notificacoes", "notificar", "mensagens automaticas",
        "avisar os clientes", "avisar meus clientes", "avise os clientes",
        "avise meus clientes", "avisos aos clientes", "mensagem automatica",
    ),
    "visits": (
        "visita", "visitar", "agendar", "agenda", "agendado", "agendada",
        "agendados", "agendadas", "foto", "fotos", "anexo", "limpeza",
        "observacoes", "acabei", "terminei", "troquei", "amanha", "vou na",
        "vou no",
    ),
    "history": (
        "desfaz", "desfazer", "desfaca", "voltar atras", "volta atras", "sem querer", "errei",
        "o que voce registrou", "o que voce fez", "o que registrei", "ultimas acoes", "historico de acoes",
    ),
    "billing": (
        "cobranca", "cobrancas", "pagamento", "pagar", "receber", "pendente", "atrasad",
        "vencimento", "assinatura", "cartao", "fatura", "cobrar",
        "pagou", "paguei", "recebi", "quitou", "quitada", "baixa", "baixar",
    ),
    "analytics": (
        "relatorio", "consumo", "faturei", "faturamento", "dosagem",
        "parametro", "parametros", "tendencia", "subindo", "descendo",
    ),
}

# "usei"/"usou" also show up when reporting a visit ("usei 400g de cloro"),
# so they only count for analytics when the message also asks for an amount
# ("quanto cloro usei na visita...").
_WEAK_ANALYTICS_TERMS = ("usou", "usei")
_AMOUNT_TERMS = ("quanto", "quantos", "total", "gastei", "gastou")


# Read-only questions about a client's pools need search_client_pools, which
# is left out of the client_pool group because, next to the write tools, it
# tempts the model into a pointless lookup before update_pool/register_pool.
_QUERY_TERMS = (
    "quais", "qual", "quantas", "lista", "listar", "mostra", "mostrar", "tem",
)
_QUERY_EXTRA_TOOLS = {"client_pool": frozenset({"search_client_pools"})}


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _has_term(normalized: str, terms) -> bool:
    return any(
        re.search(rf"(?<!\w){re.escape(term.strip())}(?!\w)", normalized)
        for term in terms
    )


def choose_tool_group(message: str) -> str | None:
    normalized = _normalize(message)
    matches = [
        group for group, terms in _INTENT_TERMS.items()
        if _has_term(normalized, terms)
    ]
    if (
        "analytics" not in matches
        and _has_term(normalized, _WEAK_ANALYTICS_TERMS)
        and _has_term(normalized, _AMOUNT_TERMS)
    ):
        matches.append("analytics")
    return matches[0] if len(matches) == 1 else None


def select_tools_for_message(
    message: str,
    all_tools: Sequence[Callable],
) -> list[Callable]:
    group = choose_tool_group(message)
    if group is None:
        return list(all_tools)

    allowed_names = TOOL_GROUPS[group]
    normalized = _normalize(message)
    if any(re.search(rf"(?<!\w){term}(?!\w)", normalized) for term in _QUERY_TERMS):
        allowed_names = allowed_names | _QUERY_EXTRA_TOOLS.get(group, frozenset())
    selected = [tool for tool in all_tools if tool.__name__ in allowed_names]
    if len(selected) != len(allowed_names):
        return list(all_tools)
    return selected