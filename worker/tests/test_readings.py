"""Offline test of the readings validation (pure, no DB, no network):
    python worker/tests/test_readings.py
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from readings import check_products, check_readings, fmt, readings_error  # noqa: E402


def keys(issues):
    return sorted(i["key"] for i in issues)


# ── leituras normais passam e viram número ────────────────────────────────────
r = check_readings({"ph": 7.2, "cloro_livre": 1.5, "alcalinidade": 100, "limpeza_filtro": True})
assert r.impossible == [] and r.unusual == []
assert r.clean == {"ph": 7.2, "cloro_livre": 1.5, "alcalinidade": 100, "limpeza_filtro": True}
assert check_readings(None).clean == {} and check_readings({}).clean == {}

# texto com vírgula e unidade vira número (o modelo às vezes manda "7,2" ou "1,5 ppm")
r = check_readings({"ph": "7,2", "cloro_livre": "1,5 ppm", "alcalinidade": " 95 "})
assert r.impossible == [] and r.clean == {"ph": 7.2, "cloro_livre": 1.5, "alcalinidade": 95}, r

# ── impossível: não grava, e sugere a vírgula perdida ──────────────────────────
r = check_readings({"ph": 72})
assert keys(r.impossible) == ["ph"] and r.impossible[0]["suggestion"] == 7.2 and "ph" not in r.clean
assert "Você quis dizer 7,2?" in r.impossible[0]["message"], r.impossible[0]["message"]
assert check_readings({"ph": 720}).impossible[0]["suggestion"] == 7.2          # duas casas
assert check_readings({"ph": -1}).impossible and check_readings({"ph": 14.1}).impossible
assert not check_readings({"ph": 14}).impossible and not check_readings({"ph": 0}).impossible  # limites incluídos
r = check_readings({"cloro_livre": 150})
assert r.impossible[0]["suggestion"] == 1.5, r.impossible
assert check_readings({"alcalinidade": 1000}).impossible[0]["suggestion"] == 100
assert "suggestion" not in check_readings({"ph": -5}).impossible[0], "sem correção óbvia, não inventa"

# não numérico, vários números, booleano, NaN/infinito
for bad in ("sete", "7 ou 8", True, [7], {"x": 1}, float("nan"), math.inf):
    assert check_readings({"ph": bad}).impossible, f"deveria rejeitar {bad!r}"

# null / texto vazio = "não informado": o modelo preenche assim o que o técnico não disse (visto no agente real:
# {"ph": 9, "cloro_livre": 1.5, "alcalinidade": None, "limpeza_filtro": None}). Descarta, não barra e não grava null.
r = check_readings({"ph": 9, "cloro_livre": 1.5, "alcalinidade": None, "limpeza_filtro": None, "cianurico": ""})
assert r.impossible == [] and r.clean == {"ph": 9, "cloro_livre": 1.5}, r
assert keys(r.unusual) == ["ph"], "o pH 9 continua pedindo confirmação"
for empty in (None, "", "   "):
    r = check_readings({"ph": empty, "alcalinidade": empty})
    assert r.impossible == [] and r.unusual == [] and r.clean == {}, repr(empty)

# ── atípica: possível, mas fora do comum -> pede confirmação ────────────────────
for key, value in [("ph", 9), ("ph", 5.9), ("cloro_livre", 12), ("alcalinidade", 30), ("alcalinidade", 250)]:
    r = check_readings({key: value})
    assert not r.impossible and keys(r.unusual) == [key] and r.clean[key] == value, (key, value, r)
# as bordas do "comum" ainda são normais
for key, value in [("ph", 6.0), ("ph", 8.5), ("cloro_livre", 10), ("alcalinidade", 40), ("alcalinidade", 200)]:
    r = check_readings({key: value}); assert not r.unusual and not r.impossible, (key, value)

# vários problemas de uma vez
r = check_readings({"ph": 72, "cloro_livre": 12, "alcalinidade": 100})
assert keys(r.impossible) == ["ph"] and keys(r.unusual) == ["cloro_livre"] and r.clean == {"cloro_livre": 12, "alcalinidade": 100}

# 0 de pH e de alcalinidade = o modelo preenchendo o que o técnico não disse (visto no agente real): descarta.
# Cloro 0 é possível (piscina sem cloro) e continua valendo.
r = check_readings({"ph": 9, "cloro_livre": 1.5, "alcalinidade": 0, "limpeza_filtro": False})
assert r.clean == {"ph": 9, "cloro_livre": 1.5, "limpeza_filtro": False} and keys(r.unusual) == ["ph"] and not r.impossible, r
assert check_readings({"ph": 0}).clean == {} and check_readings({"ph": "0"}).clean == {} and check_readings({"alcalinidade": 0.0}).clean == {}
assert check_readings({"cloro_livre": 0}).clean == {"cloro_livre": 0.0}, "cloro 0 é um valor real"
assert check_readings({"alcalinidade": 5}).clean == {"alcalinidade": 5} and keys(check_readings({"alcalinidade": 5}).unusual) == ["alcalinidade"]

# ── chaves desconhecidas e booleano do filtro ───────────────────────────────────
r = check_readings({"ph": 7, "cianurico": 45, "temperatura": "28"})
assert r.clean["cianurico"] == 45 and r.clean["temperatura"] == "28", "chave desconhecida passa intacta"
assert check_readings({"limpeza_filtro": "sim"}).clean["limpeza_filtro"] is True
assert check_readings({"limpeza_filtro": "não"}).clean["limpeza_filtro"] is False
assert check_readings({"limpeza_filtro": "talvez"}).clean["limpeza_filtro"] == "talvez"

# ── produtos ────────────────────────────────────────────────────────────────────
assert check_products(None) == [] and check_products([]) == []
assert check_products([{"nome": "Cloro", "quantidade": 400, "unidade": "g"}]) == []
assert check_products([{"nome": "Cloro", "quantidade": "1,5", "unidade": "kg"}]) == []
for bad in (0, -5, "muito", None, 10**7, float("nan")):
    assert len(check_products([{"nome": "Cloro", "quantidade": bad}])) == 1, bad
assert len(check_products([{"nome": "A", "quantidade": 1}, {"nome": "B", "quantidade": -1}, {"nome": "C", "quantidade": 0}])) == 2

# ── formato ─────────────────────────────────────────────────────────────────────
assert (fmt(7.2), fmt(8.0), fmt(0.5), fmt(100)) == ("7,2", "8", "0,5", "100")
err = readings_error(check_readings({"ph": 72}).impossible)
assert err["error"].startswith("NÃO registrei") and err["invalid_readings"] and "Confirme ou corrija" in err["error"]

print("OK — readings validation checks passed")
