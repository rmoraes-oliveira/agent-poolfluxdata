"""Testes das partes puras da liberação automática do teste pelo WhatsApp (sem banco nem rede):
  uv run python tests/test_signup.py
"""

import os
import sys
from datetime import datetime, timezone

for key in ("WAHA_BASE_URL", "WAHA_API_KEY"):
    os.environ.setdefault(key, "http://x")

here = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(here, ".."))
sys.path.insert(0, os.path.join(here, "..", "..", "webhook"))

from signup import display_name, parse_name, welcome_message  # noqa: E402
from trial_request import is_trial_request, trial_origin  # noqa: E402


def test_detector() -> None:
    yes = ["Quero testar o PoolFlux por 14 dias [ig]", "quero testar", "Quero fazer o teste", "Oi, quero o teste grátis",
           "Queria testar o sistema", "teste gratuito", "Quero testar o PoolFlux por 14 dias [grupo-fb]"]
    no = ["", None, "sair", "não quero testar nada, pare de mandar", "oi", "quanto custa?",
          "Bom dia, tudo bem? Estou com uma piscina com água verde e preciso testar o cloro da casa do cliente hoje de manhã"]
    for t in yes:
        assert is_trial_request(t), t
    for t in no:
        assert not is_trial_request(t), t
    assert trial_origin("Quero testar [IG]") == "ig"
    assert trial_origin("Quero testar") is None


def test_messages() -> None:
    ends = datetime(2026, 11, 5, 15, tzinfo=timezone.utc)
    msg = welcome_message(ends, "Carlos Silva")
    assert "Olá, Carlos!" in msg and "05/11/2026" in msg and "/tutorial" in msg
    assert display_name({"payload": {"_data": {"notifyName": "  Ana "}}}) == "Ana"
    assert display_name({"payload": {}}) == "Técnico"


def test_name() -> None:
    assert parse_name("carlos") == "Carlos"
    assert parse_name("Meu nome é Carlos Silva.") == "Carlos Silva"
    assert parse_name("João Paulo") == "João Paulo"
    assert parse_name("pode me chamar de Zé") == "Zé"
    for t in ["oi", "cadastrar cliente João", "Quais cobranças?", "registrar visita", "Cadastrar cliente Maria Silva 1199", "", None,
              "pH 7.2 cloro 1.5", "bom dia"]:
        assert parse_name(t) is None, t


if __name__ == "__main__":
    test_detector()
    test_messages()
    test_name()
    print("ok")
