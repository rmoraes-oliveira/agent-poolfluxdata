"""Tools-espiãs: mesma assinatura/schema/docstring das tools reais em
worker/agent.py, mas sem run_context nem acesso a banco — só registram a
chamada (nome + argumentos) para comparação entre modelos.

Mantidas manualmente em paralelo às tools reais (não importadas
dinamicamente) para o teste ficar simples de ler/depurar; se uma tool
real mudar de assinatura, atualize aqui também.
"""

CALL_LOG: list[dict] = []


def _log(name: str, **kwargs):
    CALL_LOG.append({"tool": name, "args": kwargs})
    return {"ok": True}


async def buscar_cliente(nome: str) -> list[dict]:
    """Busca um cliente pelo nome (busca parcial, case-insensitive)."""
    _log("buscar_cliente", nome=nome)
    return [{"id": "cliente-fake-1", "nome": "João Silva", "telefone": "5511988887777"}]


async def cadastrar_cliente(
    nome: str,
    telefone: str | None = None,
    endereco: str | None = None,
    observacoes: str | None = None,
) -> dict:
    """Cadastra um novo cliente (dono de piscina). Use antes de cadastrar
    a piscina dele, se o cliente ainda não existir (confira com
    buscar_cliente primeiro para não duplicar)."""
    return _log(
        "cadastrar_cliente", nome=nome, telefone=telefone,
        endereco=endereco, observacoes=observacoes,
    )


async def cadastrar_piscina(
    cliente_id: str,
    apelido: str | None = None,
    volume_litros: float | None = None,
    tipo_tratamento: str | None = None,
    valor_mensal: float | None = None,
    dia_cobranca: int | None = None,
) -> dict:
    """Cadastra uma piscina para um cliente já existente (use
    buscar_cliente ou cadastrar_cliente antes para ter o cliente_id).

    valor_mensal e dia_cobranca (dia do mês, 1-28) são opcionais, mas sem
    os dois preenchidos essa piscina não entra na geração automática de
    cobrança mensal — pergunte ao técnico se ele quer configurar isso já
    ou deixar para depois."""
    return _log(
        "cadastrar_piscina", cliente_id=cliente_id, apelido=apelido,
        volume_litros=volume_litros, tipo_tratamento=tipo_tratamento,
        valor_mensal=valor_mensal, dia_cobranca=dia_cobranca,
    )


async def registrar_visita(
    piscina_id: str,
    checklist: dict | None = None,
    observacoes: str | None = None,
    visita_agendada_id: str | None = None,
) -> dict:
    """Registra uma visita de manutenção em uma piscina — a piscina foi
    de fato atendida agora. Use visita_agendada_id quando esta visita
    corresponde a uma que já estava na agenda (ver listar_agenda), para
    marcá-la como concluída em vez de criar uma visita solta; omita para
    um relato espontâneo sem agendamento prévio.

    Se o técnico enviou fotos, documentos ou vídeos antes deste comando,
    eles são anexados automaticamente. Após registrar, o cliente dono da
    piscina recebe um resumo da visita (e os anexos) pelo WhatsApp dele,
    se tiver telefone cadastrado.
    """
    return _log(
        "registrar_visita", piscina_id=piscina_id, checklist=checklist,
        observacoes=observacoes, visita_agendada_id=visita_agendada_id,
    )


async def agendar_visita(
    piscina_id: str,
    data_agendada: str,
    recorrencia_tipo: str | None = None,
) -> dict:
    """Agenda uma visita futura para uma piscina. data_agendada no
    formato ISO (ex: "2026-10-15T14:00:00" ou só "2026-10-15" para o dia
    todo). Se recorrencia_tipo for informado ("semanal", "quinzenal" ou
    "mensal"), gera automaticamente as próximas ocorrências na mesma
    frequência a partir dessa data — não é preciso agendar uma a uma."""
    return _log(
        "agendar_visita", piscina_id=piscina_id, data_agendada=data_agendada,
        recorrencia_tipo=recorrencia_tipo,
    )


async def listar_agenda(dias: int = 7) -> list[dict]:
    """Lista as visitas agendadas (ainda não concluídas) para os
    próximos N dias (padrão 7), ordenadas por data. Use para o técnico
    saber quais piscinas visitar em cada dia."""
    _log("listar_agenda", dias=dias)
    return []


async def gerenciar_assinatura() -> dict:
    """Gera um link para o técnico gerenciar a própria assinatura
    PoolFluxData (trocar cartão, ver faturas, cancelar). Use quando o
    técnico pedir para ver/alterar/cancelar a assinatura, trocar forma
    de pagamento, ou pedir a fatura/recibo."""
    return _log("gerenciar_assinatura")


async def conectar_pagamentos() -> dict:
    """Gera um link para o técnico configurar o recebimento de
    pagamentos dos clientes finais dele (Stripe Connect — dados
    bancários, documentos). Use quando o técnico perguntar como receber
    pagamento dos clientes, ou antes da primeira vez que ele tentar usar
    cobrar_cliente sem ainda ter configurado isso. Depois de preencher os
    dados no link, o técnico recebe uma confirmação por WhatsApp assim
    que o Stripe aprovar (pode levar alguns minutos)."""
    return _log("conectar_pagamentos")


async def cobrar_cliente(
    cliente_id: str,
    valor: float,
    vencimento: str | None = None,
    piscina_id: str | None = None,
) -> dict:
    """Gera uma cobrança para um cliente final e devolve o link de
    pagamento (Stripe Checkout) para o técnico repassar. O dinheiro vai
    direto para a conta do técnico (Stripe Connect) — a plataforma retém
    uma pequena comissão automaticamente. Use conectar_pagamentos
    primeiro se o técnico ainda não tiver configurado o recebimento
    (o erro "conta de recebimento ainda não configurada" indica isso)."""
    return _log(
        "cobrar_cliente", cliente_id=cliente_id, valor=valor,
        vencimento=vencimento, piscina_id=piscina_id,
    )


async def relatorio_consumo_produtos(
    dias: int = 30,
    cliente_nome: str | None = None,
) -> dict:
    """Relatório de consumo de produtos químicos e faturamento recebido
    nos últimos N dias (padrão 30), opcionalmente filtrado por cliente.
    Use quando o técnico pedir um resumo/relatório do período, quanto
    gastou de produto, ou quanto faturou."""
    _log("relatorio_consumo_produtos", dias=dias, cliente_nome=cliente_nome)
    return {"periodo_dias": dias, "visitas_concluidas": 0, "consumo_produtos": [],
            "faturamento_recebido": 0.0, "cobrancas_pagas": 0}


async def sugerir_dosagem(piscina_id: str) -> dict:
    """Sugere ajuste de produtos para uma piscina, com base na última
    leitura registrada e na média das últimas visitas (histórico de
    consumo). Use quando o técnico pedir uma sugestão/dica de dosagem,
    ou perguntar se os parâmetros da piscina estão bons."""
    _log("sugerir_dosagem", piscina_id=piscina_id)
    return {"erro": "nenhuma visita concluída com checklist registrado para essa piscina ainda"}


async def consultar_cobrancas_pendentes(cliente_nome: str | None = None) -> list[dict]:
    """Lista cobranças pendentes, opcionalmente filtradas por cliente."""
    _log("consultar_cobrancas_pendentes", cliente_nome=cliente_nome)
    return []


ALL_TOOLS = [
    buscar_cliente,
    cadastrar_cliente,
    cadastrar_piscina,
    registrar_visita,
    agendar_visita,
    listar_agenda,
    consultar_cobrancas_pendentes,
    cobrar_cliente,
    gerenciar_assinatura,
    conectar_pagamentos,
    relatorio_consumo_produtos,
    sugerir_dosagem,
]
