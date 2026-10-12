"""Offline test of the tool-group router (no DB, no network):
    python worker/tests/test_tool_routing.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tool_routing import choose_tool_group, select_tools_for_message  # noqa: E402

CASES = [
    # registering a visit that mentions an applied product stays in visits
    ("registra visita do joão, ph 7.2, cloro 1.5, usei 400g de cloro granulado", "visits"),
    ("acabei de fazer a piscina da maria, ph tá 7.4", "visits"),
    # amount questions are analytics
    ("quanto cloro eu usei na casa da maria nos últimos 15 dias?", "analytics"),
    ("quanto eu faturei esse mês?", "analytics"),
    ("o pH da piscina da Maria vem subindo nas últimas visitas?", "analytics"),
    # billing / client_pool
    ("quanto ainda falta eu receber dos clientes?", "billing"),
    ("quais cobranças tão pendentes?", "billing"),
    ("quero que o assistente avise meus clientes automaticamente", "client_pool"),
    ("liga as notificações para os meus clientes", "client_pool"),
    ("me mostra a ficha da Maria Souza", "client_pool"),
    ("desfaz a última ação", "history"),
    ("errei, foi sem querer", "history"),
    ("o que você registrou hoje?", "history"),
    ("a maria pagou 280 no pix", "billing"),
    ("recebi da ana em dinheiro", "billing"),
    ("muda a mensalidade da piscina da Maria para 299 reais", "client_pool"),
    # ambiguous or unmatched -> all tools (safe fallback)
    ("usei 2kg de cloro na piscina do joão, registra", None),
    ("quanto cloro usei na visita da maria?", None),
    ("quais piscinas a Maria tem?", None),
]


def names(message):
    return {t.__name__ for t in select_tools_for_message(message, ALL)}


def _tool(name):
    async def f():
        return None
    f.__name__ = name
    return f


from tool_routing import TOOL_GROUPS  # noqa: E402

ALL = [_tool(n) for n in sorted(set().union(*TOOL_GROUPS.values()) | {"extra_tool"})]

for message, expected in CASES:
    got = choose_tool_group(message)
    assert got == expected, (message, expected, got)

# write flows must not get search_client_pools; read questions must
assert "search_client_pools" not in names("muda a mensalidade da piscina da Maria para 299 reais")
assert "search_client_pools" in names("quais piscinas a Maria tem e qual a mensalidade de cada?")
# unmatched messages get every tool
assert "extra_tool" in names("bom dia")
print("OK — tool routing checks passed")
