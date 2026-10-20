"""Montagem do primeiro contato e do follow-up a partir de marketing/whatsapp-mensagens.json.

Primeiro contato = abertura + apresentacao + beneficio (mesmo parágrafo), linha em branco, oferta (com o
link em linha própria), linha em branco, saida. Os separadores vêm do próprio JSON. Sorteia um bloco de
cada tipo, sem repetir a combinação nem a abertura do envio anterior.
"""

import ast
import json
import random
import re
import unicodedata

PARTS = ("abertura", "apresentacao", "beneficio", "oferta", "saida")


def load_messages(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _separator(raw: str) -> str:
    """O JSON guarda os separadores como texto literal entre aspas (" ' ' ", "'\\n\\n'"): aceita os dois."""
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        try:
            value = ast.literal_eval(raw)
            if isinstance(value, str):
                return value
        except (ValueError, SyntaxError):
            pass
    return raw


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


_STOP = {"de", "da", "do", "dos", "das", "e"}
_COMPANY_WORDS = {
    "piscina", "piscinas", "guardiao", "guardioes", "higienizacao", "higienizacoes", "piscineiro", "piscineiros", "ltda", "me", "mei", "eireli", "epp", "sa", "servicos",
    "servico", "limpeza", "tratamento", "manutencao", "clean", "pool", "pools", "aqua", "agua", "comercio",
    "empresa", "construcoes", "construtora", "engenharia", "lazer", "spa", "jardim", "jardinagem",
    "paisagismo", "equipamentos", "produtos", "quimicos", "clube", "hotel", "condominio", "grupo", "industria",
    "distribuidora", "loja", "center", "master", "express", "total", "brasil", "vidros", "reformas", "obras",
    "gestao", "solucoes", "assistencia", "tecnica", "consultoria", "multi", "plus", "fibras", "fibra",
}



# Nomes próprios comuns no Brasil. Só chamamos o contato pelo nome se o primeiro nome estiver aqui: sem
# esta lista, "Paraiso Das Aguas" viraria "Oi, Paraiso!". Fora da lista = abertura sem nome (seguro).
_FIRST_NAMES = set("""
adriana adriano alan alessandra alex alexandre alisson allan amanda ana anderson andre andrea andreia andressa
angela anna antonio arthur augusto beatriz bianca bruna bruno caio camila carla carlos carolina cassio catarina
cecilia celso cesar charles claudia claudio cleber cristiane cristiano cristina daniel daniela danilo davi david
debora denis diego diogo douglas edson eduardo elaine eliane elias elisangela emerson erick erica fabiana fabio
fabricio felipe fernanda fernando filipe flavia flavio francisco frederico gabriel gabriela geovane geraldo gilberto
gilmar giovana giovanni guilherme gustavo heitor helena helio henrique hugo igor ingrid isabela isabella ivan jaime
jair jaqueline jean jefferson jeferson jessica joana joao joaquim jonas jonathan jorge jose josue juliana julio
junior karina katia kelly kleber larissa laura leandro leonardo leticia lia lidia lilian livia lucas luciana luciano
lucio luis luiz luiza manoel marcela marcelo marcia marcio marco marcos marcus maria mariana mario marlon marta
mateus matheus mauricio mauro max melissa michel michele miguel milena mirella monica monique natalia nathalia
nelson neto nicolas nilton olivia otavio patricia patrick paula paulo pedro priscila rafael rafaela raimundo raphael
raul regina renan renata renato ricardo roberta roberto robson rodrigo rogerio ronaldo rosana rosangela rubens
sabrina samuel sandra sandro sebastiao sergio silvia simone sofia solange sonia stefano stephanie tais talita tania
tatiana thais thiago tiago valdir valeria valmir vanessa vera vicente victor vinicius vitor viviane wagner wallace
walter wanderley washington wellington wesley william wilson yago yuri
""".split())

def first_name(raw_name: str | None) -> str | None:
    """Primeiro nome quando o contato parece uma PESSOA; None quando parece empresa ou é ambíguo
    (uma palavra só, símbolos, números, termos de negócio)."""
    if not raw_name:
        return None
    name = re.sub(r"\s+\d{11}$", "", raw_name.strip())  # MEI: "NOME SOBRENOME 12345678901"
    if re.search(r"[\d|&/@\\_+*#()\[\]{}<>:;,.!?-]", name):
        return None
    tokens = [t for t in _norm(name).split() if t]
    if len(tokens) < 2 or any(t in _COMPANY_WORDS for t in tokens):
        return None
    head = name.split()[0]
    if not head.isalpha() or _norm(head) not in _FIRST_NAMES:
        return None
    return head.capitalize()


def _strip_name(text: str) -> str:
    text = re.sub(r",?[ \t]*\{nome\}", "", text)
    # só espaços e tabs: as quebras de linha (parágrafos e o link em linha própria) têm que sobreviver
    return re.sub(r"[ \t]{2,}", " ", text).replace(" !", "!").replace(" ,", ",")


def _fill(text: str, nome: str | None) -> str:
    out = text.replace("{nome}", nome) if nome else _strip_name(text)
    if "{" in out or "}" in out:
        raise ValueError(f"placeholder sem valor na mensagem: {out[:80]!r}")
    return out


def build_first_contact(
    data: dict, raw_name: str | None, rng: random.Random, state: dict | None = None
) -> tuple[str, str, dict]:
    """Devolve (texto, id da variação, novo estado). `state` guarda a combinação e a abertura do envio
    anterior (combo, opening) para não repeti-las."""
    state = state or {}
    nome = first_name(raw_name)
    blocks = data["blocos"]
    opening_pool = blocks["abertura"] if nome else blocks["abertura_sem_nome"]
    opening_kind = "n" if nome else "s"
    sizes = [len(opening_pool)] + [len(blocks[p]) for p in PARTS[1:]]
    last_combo, last_opening = state.get("combo"), state.get("opening")
    pick = None
    for _ in range(100):
        cand = [rng.randrange(n) for n in sizes]
        if cand == last_combo or (last_opening == [opening_kind, cand[0]]):
            continue
        pick = cand
        break
    if pick is None:
        pick = [rng.randrange(n) for n in sizes]

    seps = {k: _separator(v) for k, v in data["montagem"]["separadores"].items()}
    texts = [opening_pool[pick[0]]] + [blocks[p][i] for p, i in zip(PARTS[1:], pick[1:])]
    text = (
        texts[0] + seps["abertura|apresentacao"] + texts[1] + seps["apresentacao|beneficio"] + texts[2]
        + seps["beneficio|oferta"] + texts[3] + seps["oferta|saida"] + texts[4]
    )
    variation_id = f"{opening_kind}{pick[0]}-" + "-".join(str(i) for i in pick[1:])
    new_state = {**state, "combo": pick, "opening": [opening_kind, pick[0]]}
    return _fill(text, nome), variation_id, new_state


def build_followup(data: dict, raw_name: str | None, state: dict | None = None) -> tuple[str, str, dict]:
    """Follow-up F1..F3 em rodízio (o próximo depois do último usado)."""
    state = state or {}
    options = data["followup"]
    idx = (int(state.get("followup_idx", -1)) + 1) % len(options)
    chosen = options[idx]
    return _fill(chosen["texto"], first_name(raw_name)), chosen["id"], {**state, "followup_idx": idx}
