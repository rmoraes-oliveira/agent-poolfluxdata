"""Configuração do envio de prospecção. Tudo vem do ambiente (OUTREACH_*), com padrões conservadores."""

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path


def _num(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _pair(name: str, default: tuple[float, float]) -> tuple[float, float]:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        lo, hi = (float(x) for x in raw.split(","))
        return (min(lo, hi), max(lo, hi))
    except ValueError:
        return default


def _default_messages_file() -> str:
    for candidate in (
        Path("/app/marketing/whatsapp-mensagens.json"),
        Path(__file__).resolve().parents[2] / "marketing" / "whatsapp-mensagens.json",
    ):
        if candidate.exists():
            return str(candidate)
    return "/app/marketing/whatsapp-mensagens.json"


@dataclass(frozen=True)
class Config:
    batch_size: int = 10
    batch_gap_minutes: tuple[float, float] = (25, 30)   # intervalo entre lotes
    message_gap_seconds: tuple[float, float] = (20, 90)  # intervalo entre mensagens do lote
    typing_seconds: tuple[float, float] = (2, 8)
    window_start_hour: int = 9
    window_end_hour: int = 18                            # exclusivo: o último envio sai antes das 18h
    timezone: str = "America/Sao_Paulo"
    warmup_caps: tuple[int, ...] = (10, 20, 40)          # teto do dia 1, 2, 3; depois ritmo cheio
    daily_max: int = 150                                 # teto de segurança no ritmo cheio
    followup_business_days: int = 4
    max_consecutive_errors: int = 3
    min_delivery: float = 0.6                            # entregues / confirmáveis (>10 min de idade)
    delivery_min_sample: int = 10
    optout_max_24h: int = 5
    optout_ratio: float = 0.25
    optout_min_sample: int = 12
    poll_seconds: float = 15
    extra_holidays: tuple[date, ...] = ()
    messages_file: str = ""
    waha_url: str = "http://waha:3000"
    waha_key: str = ""
    session: str = "default"
    slack_url: str = ""

    @classmethod
    def from_env(cls) -> "Config":
        extra = []
        for part in os.environ.get("OUTREACH_EXTRA_HOLIDAYS", "").split(","):
            part = part.strip()
            if part:
                extra.append(date.fromisoformat(part))
        caps = tuple(int(x) for x in os.environ.get("OUTREACH_WARMUP_CAPS", "10,20,40").split(",") if x.strip())
        return cls(
            batch_size=int(_num("OUTREACH_BATCH_SIZE", 10)),
            batch_gap_minutes=_pair("OUTREACH_BATCH_GAP_MINUTES", (25, 30)),
            message_gap_seconds=_pair("OUTREACH_MESSAGE_GAP_SECONDS", (20, 90)),
            typing_seconds=_pair("OUTREACH_TYPING_SECONDS", (2, 8)),
            window_start_hour=int(_num("OUTREACH_WINDOW_START_HOUR", 9)),
            window_end_hour=int(_num("OUTREACH_WINDOW_END_HOUR", 18)),
            timezone=os.environ.get("OUTREACH_TIMEZONE", os.environ.get("TZ", "America/Sao_Paulo")),
            warmup_caps=caps or (10, 20, 40),
            daily_max=int(_num("OUTREACH_DAILY_MAX", 150)),
            followup_business_days=int(_num("OUTREACH_FOLLOWUP_BUSINESS_DAYS", 4)),
            max_consecutive_errors=int(_num("OUTREACH_MAX_CONSECUTIVE_ERRORS", 3)),
            min_delivery=_num("OUTREACH_MIN_DELIVERY", 0.6),
            delivery_min_sample=int(_num("OUTREACH_DELIVERY_MIN_SAMPLE", 10)),
            optout_max_24h=int(_num("OUTREACH_OPTOUT_MAX_24H", 5)),
            optout_ratio=_num("OUTREACH_OPTOUT_RATIO", 0.25),
            optout_min_sample=int(_num("OUTREACH_OPTOUT_MIN_SAMPLE", 12)),
            poll_seconds=_num("OUTREACH_POLL_SECONDS", 15),
            extra_holidays=tuple(extra),
            messages_file=os.environ.get("OUTREACH_MESSAGES_FILE") or _default_messages_file(),
            waha_url=os.environ.get("WAHA_BASE_URL", "http://waha:3000"),
            waha_key=os.environ.get("WAHA_API_KEY", ""),
            session=os.environ.get("OUTREACH_WAHA_SESSION", "default"),
            slack_url=os.environ.get("SLACK_WEBHOOK_URL", ""),
        )
