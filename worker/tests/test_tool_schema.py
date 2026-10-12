"""Offline test of the slim tool schema (no DB, no network):
    python worker/tests/test_tool_schema.py
"""

import inspect
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("APP_URL", "http://localhost")
for key in ("WAHA_BASE_URL", "WAHA_API_KEY", "GROQ_API_KEY", "S3_ENDPOINT_URL",
            "S3_ACCESS_KEY", "S3_SECRET_KEY"):
    os.environ.setdefault(key, "http://x" if key.endswith("URL") else "x")

from agno.tools.function import Function  # noqa: E402

import tools.billing as tb  # noqa: E402
import tools.clients as tc  # noqa: E402
import tools.pools as tp  # noqa: E402
import tools.scheduling as ts  # noqa: E402
import tools.visits as tv  # noqa: E402
from tool_schema import collapse_nullable, slim_function  # noqa: E402

ALL = [getattr(m, n) for m, n in [
    (tc, "search_client"), (tc, "register_client"), (tc, "update_client"),
    (tp, "register_pool"), (tp, "update_pool"), (tv, "register_visit"),
    (tv, "update_visit"), (ts, "schedule_visit"), (ts, "list_schedule"),
    (tb, "charge_client"), (tb, "mark_charge_paid"), (tb, "check_pending_charges"),
    (tb, "products_usage_report"),
]]


def main():
    # colapso: só anyOf [X, null]; outros anyOf e campos irmãos são preservados
    assert collapse_nullable({"anyOf": [{"type": "string"}, {"type": "null"}]}) == {"type": "string"}
    assert collapse_nullable({"anyOf": [{"type": "array", "items": {"type": "object"}}, {"type": "null"}]}) == {
        "type": "array", "items": {"type": "object"}}
    keep = {"anyOf": [{"type": "string"}, {"type": "integer"}]}
    assert collapse_nullable(keep) == keep
    assert collapse_nullable({"anyOf": [{"type": "string"}, {"type": "null"}], "description": "d"}) == {
        "type": "string", "description": "d"}

    for tool in ALL:
        original = Function.from_callable(tool)
        slim = slim_function(tool)

        # nenhum anyOf-null sobra; required, nomes das propriedades e descrição iguais
        assert '"null"' not in str(slim.parameters), tool.__name__
        assert slim.parameters["required"] == original.parameters["required"], tool.__name__
        assert list(slim.parameters["properties"]) == list(original.parameters["properties"]), tool.__name__
        assert slim.description == original.description, tool.__name__

        # a função continua a mesma: run_context é injetado pela assinatura, não pelo schema
        assert callable(slim.entrypoint)
        assert "run_context" in inspect.signature(slim.entrypoint).parameters, tool.__name__
        assert slim.entrypoint.__name__ == tool.__name__
        assert "run_context" not in slim.parameters["properties"], tool.__name__

        # o Agno não re-deriva o schema (senão o corte seria desfeito)
        copy = slim._per_run_copy()
        copy.process_entrypoint()
        assert '"null"' not in str(copy.parameters), tool.__name__

        # objeto reutilizável, mas a cópia por execução não altera o original
        assert slim_function(tool) is slim
        copy._run_context = object()
        assert slim._run_context is None

    print("OK — slim tool schema checks passed")


main()
