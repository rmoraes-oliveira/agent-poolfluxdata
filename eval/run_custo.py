"""A/B de custo: todas as tools vs. tools filtradas pelo roteador.

Roda cada caso duas vezes com o mesmo modelo e compara tokens/custo.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "worker"))

from agno.agent import Agent  # noqa: E402
from agno.models.openai import OpenAIChat  # noqa: E402

from casos_teste import CASOS  # noqa: E402
from tools_spy_current import ALL_TOOLS, CALL_LOG  # noqa: E402
from tool_routing import choose_tool_group, select_tools_for_message  # noqa: E402
from tool_schema import slim_tools  # noqa: E402
from agent import SYSTEM_PROMPT  # noqa: E402

MODEL_ID = os.environ.get("COST_MODEL", "gpt-4.1-mini")


async def rodar(tools, mensagem):
    CALL_LOG.clear()
    agent = Agent(
        model=OpenAIChat(id=MODEL_ID, request_params={"parallel_tool_calls": False}),
        instructions=SYSTEM_PROMPT,
        add_datetime_to_context=True,
        timezone_identifier="America/Sao_Paulo",
        datetime_format="%d/%m/%Y %H:%M",
        tools=slim_tools(tools),
    )
    out = await agent.arun(mensagem)
    m = out.metrics
    return {
        "in": m.input_tokens, "out": m.output_tokens,
        "cache": m.cache_read_tokens or 0,
        "calls": [c["tool"] for c in CALL_LOG],
    }


async def main():
    tot = {"all": [0, 0], "filt": [0, 0]}
    print(f"{'caso':<34}{'grupo':<12}{'tools':<7}{'in_all':>8}{'in_filt':>9}{'Δ%':>7}  mesma_cadeia")
    for caso in CASOS:
        filtradas = select_tools_for_message(caso["mensagem"], ALL_TOOLS)
        a = await rodar(ALL_TOOLS, caso["mensagem"])
        f = await rodar(filtradas, caso["mensagem"])
        tot["all"][0] += a["in"]; tot["all"][1] += a["out"]
        tot["filt"][0] += f["in"]; tot["filt"][1] += f["out"]
        delta = (f["in"] - a["in"]) / a["in"] * 100
        print(f"{caso['id']:<34}{(choose_tool_group(caso['mensagem']) or 'all'):<12}"
              f"{len(filtradas):<7}{a['in']:>8}{f['in']:>9}{delta:>6.0f}%  {a['calls'] == f['calls']}")
    ia, oa = tot["all"]; i_f, o_f = tot["filt"]
    print(f"\nTOTAL input: {ia} -> {i_f} ({(i_f-ia)/ia*100:.1f}%) | output: {oa} -> {o_f}")
    # gpt-4.1-mini: US$0.40/M in, US$1.60/M out
    ca = ia*0.4/1e6 + oa*1.6/1e6; cf = i_f*0.4/1e6 + o_f*1.6/1e6
    print(f"Custo estimado (gpt-4.1-mini, sem cache): US${ca:.4f} -> US${cf:.4f}")


asyncio.run(main())
