"""Kill switch: decide, a partir dos envios recentes, se o envio deve pausar. Função pura (testável sem banco)."""

from .config import Config


def kill_switch_reason(cfg: Config, recent: list[dict]) -> str | None:
    """`recent` = envios depois da última liberação (guard_since), do mais novo para o mais antigo, cada um:
       {"result": 'sent'|'erro'|'sem_whatsapp', "acked": True|False|None, "optout": bool, "age_hours": float}
    `acked` é None enquanto a confirmação ainda pode chegar (mensagem com menos de 10 min).
    Devolve o motivo da pausa, ou None se está tudo bem."""
    # 1) erros de envio seguidos (número sem WhatsApp não conta: é dado ruim, não falha do envio)
    tries = [r for r in recent if r["result"] in ("sent", "erro")]
    n = cfg.max_consecutive_errors
    if len(tries) >= n and all(r["result"] == "erro" for r in tries[:n]):
        return f"{n} erros de envio seguidos"

    sent = [r for r in recent if r["result"] == "sent"]

    # 2) queda forte na taxa de entrega (só mensagens já confirmáveis)
    judged = [r for r in sent if r["acked"] is not None][:30]
    if len(judged) >= cfg.delivery_min_sample:
        rate = sum(1 for r in judged if r["acked"]) / len(judged)
        if rate < cfg.min_delivery:
            return f"entrega caiu para {rate:.0%} nas últimas {len(judged)} mensagens (mínimo {cfg.min_delivery:.0%})"

    # 3) muitos pedidos para sair
    last_day = [r for r in sent if r["age_hours"] <= 24]
    optouts = sum(1 for r in last_day if r["optout"])
    if optouts >= cfg.optout_max_24h:
        return f"{optouts} pedidos para sair em 24 h"
    if len(last_day) >= cfg.optout_min_sample and optouts / len(last_day) >= cfg.optout_ratio:
        return f"{optouts} de {len(last_day)} destinatários pediram para sair ({optouts / len(last_day):.0%})"
    return None
