"""Janela de envio (dias úteis, horário comercial), aquecimento e dias úteis. Funções puras."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .config import Config


def easter(year: int) -> date:
    """Domingo de Páscoa (algoritmo gregoriano anônimo)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    el = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * el) // 451
    month = (h + el - 7 * m + 114) // 31
    day = (h + el - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def holidays(year: int, extra: tuple[date, ...] = ()) -> set[date]:
    """Feriados nacionais + Carnaval (seg/ter), Sexta-feira Santa e Corpus Christi (dias em que o
    comércio costuma fechar). Feriados locais entram por OUTREACH_EXTRA_HOLIDAYS."""
    fixed = [(1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25)]
    days = {date(year, m, d) for m, d in fixed}
    e = easter(year)
    days |= {e - timedelta(days=48), e - timedelta(days=47), e - timedelta(days=2), e + timedelta(days=60)}
    days |= {d for d in extra if d.year == year}
    return days


def is_business_day(d: date, extra: tuple[date, ...] = ()) -> bool:
    return d.weekday() < 5 and d not in holidays(d.year, extra)


def in_window(now: datetime, cfg: Config) -> bool:
    local = now.astimezone(ZoneInfo(cfg.timezone))
    return is_business_day(local.date(), cfg.extra_holidays) and cfg.window_start_hour <= local.hour < cfg.window_end_hour


def next_window_start(now: datetime, cfg: Config) -> datetime:
    """Primeiro instante >= now em que a janela está aberta."""
    tz = ZoneInfo(cfg.timezone)
    local = now.astimezone(tz)
    if in_window(now, cfg):
        return now
    day = local.date()
    if is_business_day(day, cfg.extra_holidays) and local.hour < cfg.window_start_hour:
        pass  # ainda hoje, quando abrir
    else:
        day += timedelta(days=1)
    while not is_business_day(day, cfg.extra_holidays):
        day += timedelta(days=1)
    return datetime(day.year, day.month, day.day, cfg.window_start_hour, tzinfo=tz)


def add_business_days(start: date, n: int, extra: tuple[date, ...] = ()) -> date:
    day = start
    while n > 0:
        day += timedelta(days=1)
        if is_business_day(day, extra):
            n -= 1
    return day


def warmup_cap(sending_day: int, cfg: Config, no_warmup: bool) -> int:
    """Teto de envios no dia. sending_day = 1 no primeiro dia com envio real. Sem aquecimento (só com a
    flag explícita) ou depois dos dias de aquecimento vale o teto de segurança daily_max."""
    if not no_warmup and 1 <= sending_day <= len(cfg.warmup_caps):
        return min(cfg.warmup_caps[sending_day - 1], cfg.daily_max)
    return cfg.daily_max
