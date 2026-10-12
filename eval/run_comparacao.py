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
isoladamente, não como conversa). Buscas preparatórias são permitidas;
a ação esperada precisa ser a última ferramenta chamada. Ao final imprime
uma tabela por modelo: quantos casos acertaram a ação e os argumentos-chave.
"""

import asyncio
import os
import sys
import unicodedata

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "worker"))

from agno.agent import Agent  # noqa: E402

from casos_teste import CASOS  # noqa: E402
from tools_spy_current import ALL_TOOLS, CALL_LOG  # noqa: E402
from tool_routing import choose_tool_group, select_tools_for_message  # noqa: E402
from tool_schema import slim_tools  # noqa: E402

# Importa o system prompt real, não uma cópia — garante que o teste usa
# exatamente o texto que roda em produção.
from agent import SYSTEM_PROMPT  # noqa: E402


def _build_candidatos():
    """Cada candidato é (nome_exibicao, factory_do_model, env_var_necessaria)."""
    candidatos = []

    if os.environ.get("OPENAI_API_KEY"):
        from agno.models.openai import OpenAIChat
        candidatos.append(("gpt-4.1-mini (atual)", lambda: OpenAIChat(
            id="gpt-4.1-mini", request_params={"parallel_tool_calls": False}
        )))
        candidatos.append(("gpt-4.1 (anterior)", lambda: OpenAIChat(
            id="gpt-4.1", request_params={"parallel_tool_calls": False}
        )))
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
                recebido_sub = valor_recebido.get(subchave)
                if recebido_sub is not None:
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


def _normalizar(texto: str) -> str:
    decomposed = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _checar_resposta(resposta: str, caso: dict) -> tuple[bool, str]:
    exige_confirmacao = caso.get("confirmacao_explicita", False)
    termos = caso.get("resposta_contem", [])
    if not exige_confirmacao and not termos:
        return True, ""

    normalizada = _normalizar(resposta)
    faltantes = [termo for termo in termos if _normalizar(termo) not in normalizada]
    if faltantes:
        return False, f"resposta não menciona: {faltantes}"

    if exige_confirmacao:
        marcadores = ("confirm", "posso", "deseja", "quer que", "autoriza", "certo")
        if "?" not in resposta or not any(marcador in normalizada for marcador in marcadores):
            return False, "resposta não pede confirmação explícita"

    return True, ""


def _ferramentas_para_caso(caso: dict) -> tuple[list, list[str]]:
    tools = select_tools_for_message(caso["mensagem"], ALL_TOOLS)
    available = {tool.__name__ for tool in tools}
    required = set(caso.get("tools_proibidas", []))
    if caso["tool_esperada"] is not None:
        required.add(caso["tool_esperada"])
    if lookup := caso.get("lookup_esperado"):
        required.add(lookup)
    return tools, sorted(required - available)


def _validar_roteamento() -> list[str]:
    failures = []
    for caso in CASOS:
        _, missing = _ferramentas_para_caso(caso)
        if missing:
            failures.append(f"{caso['id']}: ferramentas filtradas indevidamente: {missing}")
    return failures


async def rodar_caso(model_factory, caso: dict) -> dict:
    CALL_LOG.clear()
    tools, missing_tools = _ferramentas_para_caso(caso)
    if missing_tools:
        return {
            "erro": f"roteador excluiu ferramentas exigidas: {missing_tools}",
            "acertou_tool": False,
            "acertou_lookup": False,
            "acertou_args": False,
            "acertou_resposta": False,
        }

    agent = Agent(
        model=model_factory(),
        instructions=SYSTEM_PROMPT,
        add_datetime_to_context=True,
        timezone_identifier="America/Sao_Paulo",
        datetime_format="%d/%m/%Y %H:%M",
        tools=slim_tools(tools),
    )

    try:
        run_output = await agent.arun(caso["mensagem"])
    except Exception as err:
        return {"erro": f"exceção ao rodar: {err}"}

    resposta = run_output.content or ""
    resposta_ok, resposta_detalhe = _checar_resposta(resposta, caso)
    tool_esperada = caso["tool_esperada"]
    lookup_esperado = caso.get("lookup_esperado")

    if tool_esperada is None:
        tools_proibidas = set(caso.get("tools_proibidas", []))
        chamadas_proibidas = [
            call["tool"] for call in CALL_LOG
            if call["tool"] in tools_proibidas
        ]
        acertou_lookup = lookup_esperado is None or any(
            call["tool"] == lookup_esperado for call in CALL_LOG
        )
        acertou_tool = not chamadas_proibidas
        return {
            "tool_chamada": CALL_LOG[-1]["tool"] if CALL_LOG else None,
            "tools_chamadas": [call["tool"] for call in CALL_LOG],
            "acertou_tool": acertou_tool,
            "acertou_lookup": acertou_lookup,
            "acertou_args": True,
            "acertou_resposta": resposta_ok,
            "detalhe": "; ".join(filter(None, [
                "ação financeira bloqueada" if acertou_tool else (
                    f"ação sem confirmação: {chamadas_proibidas}"
                ),
                "lookup obrigatório ausente" if not acertou_lookup else "",
                resposta_detalhe,
            ])),
        }

    if not CALL_LOG:
        return {"tool_chamada": None, "tools_chamadas": [],
                "acertou_tool": False,
                "acertou_lookup": lookup_esperado is None,
                "acertou_args": False,
                "acertou_resposta": resposta_ok,
                "detalhe": "nenhuma tool foi chamada"}

    # Ações que usam dados de entidades precisam de lookup anterior na mesma mensagem.
    chamada = CALL_LOG[-1]
    acertou_lookup = lookup_esperado is None or any(
        call["tool"] == lookup_esperado for call in CALL_LOG[:-1]
    )
    acertou_tool = chamada["tool"] == tool_esperada
    if not acertou_tool:
        return {"tool_chamada": chamada["tool"],
                "tools_chamadas": [call["tool"] for call in CALL_LOG],
                "acertou_tool": False,
                "acertou_lookup": acertou_lookup,
                "acertou_args": False,
                "acertou_resposta": resposta_ok,
                "detalhe": "tool errada"}

    acertou_args, detalhe = _checar_args(caso["args_chave"], chamada["args"])
    if not acertou_lookup:
        detalhe = "; ".join(filter(None, [detalhe, "lookup obrigatório ausente"]))
    if resposta_detalhe:
        detalhe = "; ".join(filter(None, [detalhe, resposta_detalhe]))
    return {"tool_chamada": chamada["tool"],
            "tools_chamadas": [call["tool"] for call in CALL_LOG],
            "acertou_tool": True,
            "acertou_lookup": acertou_lookup,
            "acertou_args": acertou_args,
            "acertou_resposta": resposta_ok,
            "detalhe": detalhe}


REPETICOES = int(os.environ.get("EVAL_REPS", "3"))


def _completo(r: dict) -> bool:
    return all(r.get(chave, False) for chave in (
        "acertou_tool", "acertou_lookup", "acertou_args", "acertou_resposta"
    ))


async def main():
    route_failures = _validar_roteamento()
    if route_failures:
        print("Falha na validação do roteamento de ferramentas:")
        for failure in route_failures:
            print(f"  {failure}")
        return

    print(f"Roteamento validado para {len(CASOS)} casos.")
    candidatos = _build_candidatos()
    if only := os.environ.get("EVAL_MODELS"):
        candidatos = [c for c in candidatos if only.casefold() in c[0].casefold()]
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
            if (ids := os.environ.get("EVAL_CASES")) and caso["id"] not in ids.split(","):
                continue
            rodadas = [await rodar_caso(factory, caso) for _ in range(REPETICOES)]
            resultados[nome].append((caso["id"], rodadas))
            ok = [_completo(r) for r in rodadas]
            status = "✅" if all(ok) else ("🟡" if any(r.get("acertou_tool") for r in rodadas) else "❌")
            print(f"  {status} {caso['id']}: {sum(ok)}/{REPETICOES}")
            if not all(ok):
                for r in rodadas:
                    if not _completo(r):
                        print(f"      {r}")
                        break

    print(f"\n\n{'=' * 60}")
    print(f"RESUMO ({REPETICOES} repetições por caso)")
    print("=" * 60)
    print(f"{'Modelo':<28} {'Tool certa':<14} {'Completo':<14}")
    for nome, casos_resultado in resultados.items():
        total = len(casos_resultado) * REPETICOES
        acertou_tool = sum(r.get("acertou_tool", False) for _, rs in casos_resultado for r in rs)
        acertou_tudo = sum(_completo(r) for _, rs in casos_resultado for r in rs)
        print(f"{nome:<28} {acertou_tool}/{total:<10} {acertou_tudo}/{total} "
              f"({acertou_tudo / total:.0%})")


if __name__ == "__main__":
    asyncio.run(main())
