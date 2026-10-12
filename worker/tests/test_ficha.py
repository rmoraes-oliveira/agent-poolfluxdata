"""Offline test of the client file formatting and trend (pure, no DB):
    python worker/tests/test_ficha.py
"""

import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from ficha import format_ficha, trend  # noqa: E402

TODAY = date(2026, 10, 12)
at = lambda d, h=15: datetime(2026, 10, d, h, tzinfo=timezone.utc)  # noqa: E731


def data(**over):
    base = {
        "client": {"id": "c", "name": "Maria Souza", "phone": "11988887777", "address": "Rua das Palmeiras 99",
                   "notes": None, "billing_day": 1, "active": True},
        "pools": [{"id": "p", "nickname": "Casa", "volume_liters": 30000, "monthly_fee": 280, "active": True}],
        "visits": [], "next_visit": None, "charges": [],
    }
    base.update(over)
    return base


# ── tendência ───────────────────────────────────────────────────────────────────
assert trend([7.6, 7.4, 7.0], "ph") == "7 → 7,4 → 7,6 (subindo)"
assert trend([7.0, 7.2, 7.6], "ph") == "7,6 → 7,2 → 7 (caindo)"
assert trend([7.2, 7.3, 7.2], "ph") == "7,2 → 7,3 → 7,2 (estável)"
assert trend([7.2, 7.4], "ph") is None, "menos de 3 leituras: sem tendência"
# foi e voltou: NÃO é "subindo" só porque a última é maior que a primeira (caso real: 7,1 → 8 → 9 → 7,1 → 7,3)
assert trend([7.3, 7.1, 9.0, 8.0, 7.1], "ph") == "7,1 → 8 → 9 → 7,1 → 7,3 (oscilando)"
assert trend([7.1, 9.0, 7.3], "ph") == "7,3 → 9 → 7,1 (oscilando)"
assert trend([7.5, 7.0, 7.2], "ph") == "7,2 → 7 → 7,5 (oscilando)" or "estável" in trend([7.5, 7.0, 7.2], "ph"), "variação pequena e irregular"
assert trend([7.4, 7.4, 7.4], "ph") == "7,4 → 7,4 → 7,4 (estável)"
assert trend([1.0, 2.0, 3.0], "cloro_livre") == "3 → 2 → 1 (caindo)"
assert trend([80, 95, 100], "alcalinidade") == "100 → 95 → 80 (caindo)"
assert trend([100, 105, 108], "alcalinidade") == "108 → 105 → 100 (estável)", "variação pequena não é tendência"

# ── ficha completa ──────────────────────────────────────────────────────────────
full = data(
    visits=[
        {"visit_date": at(9), "checklist": {"ph": 8.9, "cloro_livre": 1.5, "alcalinidade": 95, "limpeza_filtro": True}, "notes": "água turva", "nickname": "Casa"},
        {"visit_date": at(2), "checklist": {"ph": 7.6, "cloro_livre": 1.8}, "notes": None, "nickname": "Casa"},
        {"visit_date": at(1), "checklist": '{"ph": 7.2, "cloro_livre": 2.0}', "notes": None, "nickname": "Casa"},   # jsonb como texto
        {"visit_date": at(0 + 1, 10), "checklist": {"ph": 7.0}, "notes": None, "nickname": "Casa"},
    ],
    next_visit={"scheduled_date": at(15, 12), "nickname": "Casa"},
    charges=[
        {"amount": 280, "status": "overdue", "due_date": date(2026, 9, 30)},
        {"amount": 280, "status": "pending", "due_date": date(2026, 10, 15)},
    ],
)
text = format_ficha(full, TODAY)
for expected in [
    "👤 *Maria Souza*", "📞 11988887777 · Rua das Palmeiras 99", "💰 Cobrança no dia 1",
    "• Casa — 30.000 L — R$ 280,00/mês",
    "• 09/10 — pH 8,9 · cloro 1,5 · alcalinidade 95 · filtro limpo · água turva",
    "• 02/10 — pH 7,6 · cloro 1,8",
    "Tendência — pH: 7 → 7,2 → 7,6 → 8,9 (subindo)", "Tendência — cloro: 2 → 1,8 → 1,5 (caindo)",
    "⚠️ pH 8,9 na última visita: fora do comum (6 a 8,5)",
    "📅 Próxima visita: 15/10 (Casa)",
    "💳 Em aberto: R$ 560,00 (2 cobrança(s)) — 1 atrasada(s) (R$ 280,00, a mais antiga há 12 dia(s))",
]:
    assert expected in text, f"faltou: {expected!r}\n---\n{text}"
assert text.count("• ") == 1 + 3, "mostra só as 3 últimas visitas (mais a piscina)"
assert "alerta" not in text.lower()

# ── casos vazios e inativo ──────────────────────────────────────────────────────
empty = format_ficha(data(pools=[]), TODAY)
assert "Nenhuma piscina cadastrada" in empty and "Nenhuma visita concluída ainda" in empty and "Sem cobranças em aberto" in empty
assert "Próxima visita" not in empty
inactive = format_ficha(data(client={**data()["client"], "active": False, "phone": None, "address": None, "billing_day": None}), TODAY)
assert "INATIVO" in inactive and "📞" not in inactive and "Cobrança no dia" not in inactive
# piscina inativa não aparece na lista; leitura normal não gera aviso
only_ok = format_ficha(data(pools=[{"id": "x", "nickname": "Velha", "volume_liters": 1000, "monthly_fee": None, "active": False}],
                            visits=[{"visit_date": at(9), "checklist": {"ph": 7.2}, "notes": None, "nickname": "X"}]), TODAY)
assert "Velha" not in only_ok and "⚠️" not in only_ok and "Tendência" not in only_ok
# visita sem medições
assert "sem medições" in format_ficha(data(visits=[{"visit_date": at(9), "checklist": {}, "notes": None, "nickname": "X"}]), TODAY)
# valores estranhos no banco não quebram a ficha
weird = format_ficha(data(visits=[{"visit_date": None, "checklist": "isto não é json", "notes": None, "nickname": None}] ), TODAY)
assert "—" in weird and "sem medições" in weird

print("OK — client file formatting checks passed")
