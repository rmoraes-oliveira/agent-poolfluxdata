"""Compara diferentes modelos LLM na mesma bateria de decisões de
tool-calling do agente PoolFluxData — usa as tools-espiãs (mesmo
schema/docstring das tools reais, sem banco) e o SYSTEM_PROMPT real
importado direto de worker/agent.py, para ficar fiel ao que roda em
produção. Não faz nenhuma chamada real a WhatsApp/Postgres/Stripe.

Uso:
    cd eval && uv run python run_comparacao.py

Requer as chaves de API dos provedores que você quiser testar
(OPENAI_API_KEY, GROQ_API_KEY, GOOGLE_API_KEY/GEMINI_API_KEY) — modelos
sem chave configurada são pulados automaticamente, com aviso.

Cada modelo roda TODOS os casos de eval/casos_teste.py, um agente novo
por caso (sem histórico entre casos — cada mensagem é avaliada
isoladamente, não como conversa). Ao final imprime uma tabela por
modelo: quantos casos acertaram a tool esperada e os argumentos-chave.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "worker"))

from agno.agent import Agent  # noqa: E402

from casos_teste import CASOS  # noqa: E402
from tools_spy import ALL_TOOLS, CALL_LOG  # noqa: E402

# Importa o system prompt real, não uma cópia — garante que o teste usa
# exatamente o texto que roda em produção.
from agent import SYSTEM_PROMPT  # noqa: E402


def _build_candidatos():
    """Cada candidato é (nome_exibicao, factory_do_model, env_var_necessaria)."""
    candidatos = []

    if os.environ.get("OPENAI_API_KEY"):
        from agno.models.openai import OpenAIChat
        candidatos.append(("gpt-4.1-mini (atual)", lambda: OpenAIChat(id="gpt-4.1-mini")))
        candidatos.append(("gpt-4.1 (anterior)", lambda: OpenAIChat(id="gpt-4.1")))
    else:
        print("⚠️  OPENAI_API_KEY não configurada — pulando gpt-4.1-mini e gpt-4.1")

    if os.environ.get("GROQ_API_KEY"):
        from agno.models.groq import Groq
        # ATENÇÃO: o catálogo de modelos da Groq muda com frequência —
        # confira os IDs disponíveis em
        # `curl https://api.groq.com/openai/v1/models -H "Authorization: Bearer $GROQ_API_KEY"`
        # antes de rodar, o id abaixo pode ter saído de catálogo.
        candidatos.append(("Llama 4 Scout (Groq)", lambda: Groq(id="meta-llama/llama-4-scout-17b-16e-instruct")))
    else:
        print("⚠️  GROQ_API_KEY não configurada — pulando Llama 4 Scout")

    gemini_key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
    if gemini_key:
        from agno.models.google import Gemini
        candidatos.append(("Gemini 2.5 Flash-Lite", lambda: Gemini(id="gemini-2.5-flash-lite")))
    else:
        print("⚠️  GOOGLE_API_KEY/GEMINI_API_KEY não configurada — pulando Gemini")

    return candidatos


def _checar_args(esperado: dict, recebido: dict) -> tuple[bool, str]:
    """Confere só os campos presentes em `esperado` (args_chave) — os
    demais argumentos que o modelo mandou são ignorados na comparação."""
    for chave, valor_esperado in esperado.items():
        valor_recebido = recebido.get(chave)
        if isinstance(valor_esperado, dict):
            # checklist parcial: cada campo esperado precisa bater,
            # campos extras no recebido são OK.
            if not isinstance(valor_recebido, dict):
                return False, f"campo '{chave}' não é dict: {valor_recebido!r}"
            for subchave, subvalor in valor_esperado.items():
                if recebido_sub := valor_recebido.get(subchave):
                    if abs(float(recebido_sub) - float(subvalor)) > 0.01:
                        return False, f"{chave}.{subchave}: esperado {subvalor}, recebido {recebido_sub}"
                else:
                    return False, f"{chave}.{subchave} ausente"
        elif isinstance(valor_esperado, (int, float)):
            if valor_recebido is None or abs(float(valor_recebido) - float(valor_esperado)) > 0.01:
                return False, f"{chave}: esperado {valor_esperado}, recebido {valor_recebido!r}"
        else:
            if not valor_recebido or str(valor_esperado).lower() not in str(valor_recebido).lower():
                return False, f"{chave}: esperado conter {valor_esperado!r}, recebido {valor_recebido!r}"
    return True, ""


async def rodar_caso(model_factory, caso: dict) -> dict:
    CALL_LOG.clear()

    agent = Agent(
        model=model_factory(),
        system_message=SYSTEM_PROMPT,
        tools=ALL_TOOLS,
    )

    try:
        await agent.arun(caso["mensagem"])
    except Exception as err:
        return {"erro": f"exceção ao rodar: {err}"}

    if not CALL_LOG:
        return {"tool_chamada": None, "acertou_tool": False, "acertou_args": False,
                "detalhe": "nenhuma tool foi chamada"}

    # Considera a primeira tool chamada (a maioria dos casos espera uma só).
    chamada = CALL_LOG[0]
    acertou_tool = chamada["tool"] == caso["tool_esperada"]
    if not acertou_tool:
        return {"tool_chamada": chamada["tool"], "acertou_tool": False,
                "acertou_args": False, "detalhe": "tool errada"}

    acertou_args, detalhe = _checar_args(caso["args_chave"], chamada["args"])
    return {"tool_chamada": chamada["tool"], "acertou_tool": True,
            "acertou_args": acertou_args, "detalhe": detalhe}


async def main():
    candidatos = _build_candidatos()
    if not candidatos:
        print("\nNenhuma chave de API configurada. Configure ao menos uma de:")
        print("  OPENAI_API_KEY, GROQ_API_KEY, GOOGLE_API_KEY/GEMINI_API_KEY")
        return

    resultados = {}  # nome_modelo -> lista de (caso_id, resultado)

    for nome, factory in candidatos:
        print(f"\n{'=' * 60}")
        print(f"Rodando: {nome}")
        print("=" * 60)
        resultados[nome] = []
        for caso in CASOS:
            r = await rodar_caso(factory, caso)
            resultados[nome].append((caso["id"], r))
            status = "✅" if r.get("acertou_tool") and r.get("acertou_args") else (
                "🟡" if r.get("acertou_tool") else "❌"
            )
            print(f"  {status} {caso['id']}: {r}")

    print(f"\n\n{'=' * 60}")
    print("RESUMO")
    print("=" * 60)
    print(f"{'Modelo':<28} {'Tool certa':<12} {'Tool+args certos':<18}")
    for nome, casos_resultado in resultados.items():
        total = len(casos_resultado)
        acertou_tool = sum(1 for _, r in casos_resultado if r.get("acertou_tool"))
        acertou_tudo = sum(1 for _, r in casos_resultado if r.get("acertou_tool") and r.get("acertou_args"))
        print(f"{nome:<28} {acertou_tool}/{total:<10} {acertou_tudo}/{total}")


if __name__ == "__main__":
    asyncio.run(main())
