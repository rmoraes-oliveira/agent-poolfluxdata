"""Schema enxuto das tools enviado ao modelo.

O Agno deriva o JSON schema dos type hints: todo parâmetro `X | None = None`
vira `{"anyOf": [{"type": "X"}, {"type": "null"}]}`, bem mais comprido que
`{"type": "X"}`. Os parâmetros opcionais já ficam fora de `required`, então o
`null` explícito não acrescenta informação: o modelo simplesmente omite o
parâmetro. Aqui o `anyOf` com `null` é colapsado no tipo base. A função Python
continua aceitando None (os type hints não mudam), então nada muda se o modelo
mandar null mesmo assim.
"""

from collections.abc import Callable, Sequence

from agno.tools.function import Function

_NULL = {"type": "null"}
_cache: dict[Callable, Function] = {}


def collapse_nullable(node):
    """`anyOf: [X, null]` -> X, recursivamente. Outros `anyOf` ficam intactos."""
    if isinstance(node, dict):
        options = node.get("anyOf")
        if isinstance(options, list) and len(options) == 2 and _NULL in options:
            base = next(option for option in options if option != _NULL)
            rest = {key: value for key, value in node.items() if key != "anyOf"}
            return collapse_nullable({**base, **rest})
        return {key: collapse_nullable(value) for key, value in node.items()}
    if isinstance(node, list):
        return [collapse_nullable(item) for item in node]
    return node


def slim_function(tool: Callable) -> Function:
    """Function do Agno para `tool` com o schema colapsado. O objeto é reutilizável
    entre execuções: o Agno faz uma cópia por execução (`_per_run_copy`), então o
    run_context de um tenant não vaza para outro."""
    cached = _cache.get(tool)
    if cached is None:
        cached = Function.from_callable(tool)
        cached.parameters = collapse_nullable(cached.parameters)
        # Sem isto o Agno re-derivaria o schema dos type hints e desfaria o corte.
        cached.skip_entrypoint_processing = True
        _cache[tool] = cached
    return cached


def slim_tools(tools: Sequence[Callable]) -> list[Function]:
    return [slim_function(tool) for tool in tools]
