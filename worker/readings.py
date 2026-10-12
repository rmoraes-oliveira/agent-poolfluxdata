"""Validação das leituras de uma visita (pH, cloro livre, alcalinidade) e das quantidades de produto.

O risco que isto cobre: o técnico fala ou digita "pH 7,2" e o áudio/modelo grava 72 (ou 7.2 vira "7,2"
texto), e o dado errado fica no banco e contamina relatórios, tendências e sugestão de dosagem.

Três resultados por leitura:
  - ok: grava.
  - atípica (dentro do possível, fora do comum): pede confirmação do técnico antes de gravar.
  - impossível (fora do que a química permite): NÃO grava; devolve o motivo e, se achar, a correção provável
    ("pH 72? você quis dizer 7,2?").

Módulo puro (sem Agno nem banco). As faixas são conservadoras e ficam num só lugar para ajustar.
"""

import math
import re
from dataclasses import dataclass, field

# hard = limite físico/químico (fora disso não existe); typical = faixa de uma piscina normal.
# Cloro e alcalinidade em ppm (mg/L).
RANGES = {
    "ph": {"label": "pH", "hard": (0.0, 14.0), "typical": (6.0, 8.5)},
    "cloro_livre": {"label": "cloro livre", "hard": (0.0, 50.0), "typical": (0.0, 10.0)},
    "alcalinidade": {"label": "alcalinidade", "hard": (0.0, 500.0), "typical": (40.0, 200.0)},
}

# Leituras em que 0 é "não informado": pH 0 e alcalinidade 0 são impossíveis na prática.
_PLACEHOLDER_ZERO = {"ph", "alcalinidade"}

MAX_PRODUCT_QUANTITY = 100_000  # sem unidade fixa (g, kg, L, ml): só barra o absurdo evidente

_NUMBER = re.compile(r"[-+]?\d+(?:[.,]\d+)?")
_TRUE = {"sim", "s", "feito", "limpo", "limpei", "true", "ok"}
_FALSE = {"nao", "não", "n", "false", "sujo"}


def fmt(value: float) -> str:
    """7.2 -> '7,2'; 8.0 -> '8'."""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text.replace(".", ",")


@dataclass
class ReadingsCheck:
    clean: dict = field(default_factory=dict)  # valores já convertidos para número (ou booleano)
    impossible: list[dict] = field(default_factory=list)
    unusual: list[dict] = field(default_factory=list)


def _to_number(value) -> float | None:
    """Número a partir de 7.2, '7,2' ou '7,2 ppm'. None se não for UM número claro (ex.: '7 ou 8')."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, str):
        found = _NUMBER.findall(value)
        if len(found) == 1:
            return float(found[0].replace(",", "."))
    return None


def _suggest(value: float, hard: tuple[float, float], typical: tuple[float, float]) -> float | None:
    """Correção provável de um valor impossível por vírgula perdida: divide por 10, 100 ou 1000."""
    for divisor in (10, 100, 1000):
        candidate = value / divisor
        if typical[0] <= candidate <= typical[1]:
            return candidate
    for divisor in (10, 100, 1000):
        candidate = value / divisor
        if hard[0] <= candidate <= hard[1]:
            return candidate
    return None


def check_readings(checklist: dict | None) -> ReadingsCheck:
    """Valida o checklist (chaves já normalizadas: ph, cloro_livre, alcalinidade, limpeza_filtro).
    Chaves desconhecidas passam intactas: não apagamos dado que não conhecemos."""
    result = ReadingsCheck()
    for key, raw in (checklist or {}).items():
        # O modelo manda null (ou texto vazio) para o que o técnico não disse: é "não informado", não um
        # valor inválido. Descarta a chave em vez de gravar um null ou barrar a visita.
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        spec = RANGES.get(key)
        # pH 0 e alcalinidade 0 não existem em água de piscina: é o modelo preenchendo com 0 o que o técnico
        # não disse (visto no agente real). Trata como "não informado". Cloro 0 é possível (piscina sem
        # cloro), então esse 0 vale e segue para a validação normal.
        if key in _PLACEHOLDER_ZERO and _to_number(raw) == 0:
            continue
        if spec is None:
            if key == "limpeza_filtro" and isinstance(raw, str):
                word = raw.strip().lower()
                result.clean[key] = True if word in _TRUE else (False if word in _FALSE else raw)
            else:
                result.clean[key] = raw
            continue

        label = spec["label"]
        value = _to_number(raw)
        if value is None:
            result.impossible.append({
                "key": key, "value": raw,
                "message": f"{label} {raw!r} não é um número válido: peça o valor ao técnico",
            })
            continue

        low, high = spec["hard"]
        t_low, t_high = spec["typical"]
        if value < low or value > high:
            suggestion = _suggest(value, spec["hard"], spec["typical"])
            message = f"{label} {fmt(value)} é impossível (vai de {fmt(low)} a {fmt(high)})"
            if suggestion is not None:
                message += f". Você quis dizer {fmt(suggestion)}?"
            result.impossible.append({
                "key": key, "value": value, "message": message,
                **({"suggestion": suggestion} if suggestion is not None else {}),
            })
            continue

        result.clean[key] = int(value) if value.is_integer() and key == "alcalinidade" else value
        if value < t_low or value > t_high:
            result.unusual.append({
                "key": key, "value": value,
                "message": f"{label} {fmt(value)} está fora do comum (o normal é {fmt(t_low)} a {fmt(t_high)})",
            })
    return result


def check_products(products: list[dict] | None) -> list[dict]:
    """Quantidades de produto impossíveis (zero, negativa, não numérica ou absurda). Lista vazia = ok."""
    problems = []
    for item in products or []:
        name = str(item.get("nome") or "produto")
        quantity = _to_number(item.get("quantidade"))
        if quantity is None or quantity <= 0 or quantity > MAX_PRODUCT_QUANTITY:
            problems.append({
                "product": name, "value": item.get("quantidade"),
                "message": f"quantidade inválida para {name}: {item.get('quantidade')!r} (use um número maior que zero)",
            })
    return problems


def readings_error(issues: list[dict]) -> dict:
    """Resposta de ferramenta quando há leitura impossível: nada é gravado e o agente pergunta ao técnico."""
    return {
        "error": "NÃO registrei: " + "; ".join(i["message"] for i in issues)
        + ". Confirme ou corrija o valor com o técnico antes de registrar.",
        "invalid_readings": issues,
    }


def unusual_summary(issues: list[dict]) -> str:
    return "; ".join(i["message"] for i in issues)
