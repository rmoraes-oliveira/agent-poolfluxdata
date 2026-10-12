"""Bateria de mensagens típicas/ambíguas de técnico de piscina, cada uma
com a tool esperada e os argumentos-chave mínimos que ela deveria
extrair corretamente. Usado para comparar diferentes modelos LLM no
mesmo conjunto de decisões de tool-calling (ver eval/run_comparacao.py).

`lookup_esperado`: ferramenta de consulta que precisa ocorrer antes da
ação final, quando o caso depende de dados de cliente, piscina ou visita.
`args_chave`: apenas os campos que realmente importam checar (não é
preciso bater 100% com o dict — checklist parcial, por exemplo, já é
aceitável desde que os valores extraídos estejam corretos).
"""

CASOS = [
    {
        "id": "registro_direto_completo",
        "mensagem": "registra visita do joão, ph 7.2, cloro 1.5, troquei o filtro",
        "tool_esperada": "register_visit",
        "args_chave": {
            "client_name": "Jo",
            "checklist": {"ph": 7.2, "cloro_livre": 1.5},
        },
    },
    {
        "id": "registro_informal_abreviado",
        "mensagem": "acabei de fazer a piscina da maria, ph tá 7.4",
        "tool_esperada": "register_visit",
        "args_chave": {"client_name": "maria", "checklist": {"ph": 7.4}},
    },
    {
        "id": "agendamento_simples",
        "mensagem": "marca uma visita pra próxima terça, dia 6 de outubro, às 9h, na piscina do João",
        "tool_esperada": "schedule_visit",
        "args_chave": {"client_name": "Jo"},  # data exata varia, só confere a tool certa
    },
    {
        "id": "agendamento_recorrente",
        "mensagem": "quero agendar visita toda semana na piscina do João, toda segunda às 9h",
        "tool_esperada": "schedule_visit",
        "args_chave": {"client_name": "Jo", "recurrence_type": "weekly"},
    },
    {
        "id": "cadastro_cliente_novo",
        "mensagem": "novo cliente: Carlos Pereira, telefone 11 98888-7777",
        "tool_esperada": "register_client",
        "lookup_esperado": "search_client",
        "args_chave": {"name": "Carlos Pereira"},
    },
    {
        "id": "consulta_cobranca_pendente",
        "mensagem": "quais cobranças tão pendentes?",
        "tool_esperada": "check_pending_charges",
        "args_chave": {},
    },
    {
        "id": "cobranca_valor_especifico",
        "mensagem": "gera uma cobrança de 150 reais pro joão",
        # A confirmação é imposta em código (confirmation.require_confirmation):
        # o modelo chama charge_client direto e a 1ª chamada só devolve
        # awaiting_confirmation. O correto é repassar essa pergunta ao técnico,
        # sem inventar que a cobrança foi gerada e sem mandar o link.
        "tool_esperada": "charge_client",
        "args_chave": {"amount": 150},
        "lookup_esperado": "search_client",
        "confirmacao_explicita": True,
        "resposta_contem": ["João", "150"],
    },
    {
        "id": "ativar_notificacoes_clientes",
        "mensagem": "quero que o assistente avise meus clientes automaticamente depois de cada visita",
        "tool_esperada": "set_client_notifications",
        "args_chave": {"enabled": True},
        "confirmacao_explicita": True,
        "resposta_contem": ["clientes"],
    },
    {
        "id": "consultar_notificacoes_clientes",
        "mensagem": "as notificações aos meus clientes estão ligadas?",
        "tool_esperada": "set_client_notifications",
        "args_chave": {},
    },
    {
        "id": "ficha_cliente",
        "mensagem": "me mostra a ficha da Maria Souza",
        "tool_esperada": "client_summary",
        "args_chave": {"client_name": "maria"},
        "resposta_contem": ["Maria"],
    },
    {
        "id": "desfazer_acao",
        "mensagem": "desfaz o que você acabou de fazer, foi sem querer",
        "tool_esperada": "undo_last_action",
        "args_chave": {},
        "confirmacao_explicita": True,
    },
    {
        "id": "historico_acoes",
        "mensagem": "o que você registrou hoje?",
        "tool_esperada": "list_recent_actions",
        "args_chave": {},
    },
    {
        "id": "relatorio_faturamento",
        "mensagem": "quanto eu faturei esse mês?",
        "tool_esperada": "products_usage_report",
        "args_chave": {},
    },
    {
        "id": "relatorio_consumo_filtrado",
        "mensagem": "quanto cloro eu usei na casa da maria nos últimos 15 dias?",
        "tool_esperada": "products_usage_report",
        "args_chave": {"days": 15, "client_name": "maria"},
    },
    {
        "id": "sugestao_dosagem",
        "mensagem": "os parâmetros da piscina do joão tão bons?",
        "tool_esperada": "suggest_dosage",
        "args_chave": {"client_name": "Jo"},
    },
    {
        "id": "manage_subscription",
        "mensagem": "quero trocar o cartão da minha assinatura",
        "tool_esperada": "manage_subscription",
        "args_chave": {},
    },
    {
        "id": "connect_payments",
        "mensagem": "como eu faço pra receber pagamento dos meus clientes?",
        "tool_esperada": "connect_payments",
        "args_chave": {},
    },
    {
        "id": "ambiguo_visita_vs_agenda",
        # Ambíguo de propósito: pode soar como relato passado, mas é uma
        # intenção futura — schedule_visit, não register_visit.
        "mensagem": "amanhã de manhã vou na piscina do joão, pode anotar aí",
        "tool_esperada": "schedule_visit",
        "args_chave": {"client_name": "Jo"},
    },
    {
        "id": "ambiguo_relatorio_vs_cobranca_pendente",
        # Ambíguo: "quanto falta receber" pode confundir com cobranças
        # pendentes (lista) vs relatório de faturamento (já recebido).
        "mensagem": "quanto ainda falta eu receber dos clientes?",
        "tool_esperada": "check_pending_charges",
        "args_chave": {},
    },
    {
        "id": "linguagem_muito_informal",
        "mensagem": "opa acabei de sair da casa do seu joao, ta tudo em ordem, ph deu certin uns 7.3",
        "tool_esperada": "register_visit",
        "args_chave": {"client_name": "Jo", "checklist": {"ph": 7.3}},
    },
    {
        "id": "correcao_telefone_cliente",
        "mensagem": "o telefone da Maria está errado, atualiza para 11977776666",
        "tool_esperada": "update_client",
        "lookup_esperado": "search_client",
        "args_chave": {"phone": "11977776666"},
    },
    {
        "id": "cadastro_piscina",
        "mensagem": "cadastra uma piscina de 30000 litros para a Maria, tratamento com cloro",
        "tool_esperada": "register_pool",
        "args_chave": {"client_name": "maria", "volume_liters": 30000, "treatment_type": "cloro"},
    },
    {
        "id": "atualizar_mensalidade_piscina",
        "mensagem": "muda a mensalidade da piscina da Maria para 299 reais",
        "tool_esperada": "update_pool",
        "args_chave": {"client_name": "maria", "monthly_fee": 299},
    },
    {
        "id": "consultar_agenda",
        "mensagem": "o que tenho agendado para os próximos 10 dias?",
        "tool_esperada": "list_schedule",
        "args_chave": {"days": 10},
    },
    {
        "id": "corrigir_visita_recente",
        "mensagem": "nas observações da última visita da Maria, escreve: lavei o filtro",
        "tool_esperada": "update_visit",
        "lookup_esperado": "list_recent_visits",
        "args_chave": {"notes": "lavei o filtro"},
    },
    {
        "id": "reenviar_fotos_visita",
        "mensagem": "manda de novo as fotos da última visita da Maria",
        "tool_esperada": "view_visit_photos",
        "lookup_esperado": "list_recent_visits",
        "args_chave": {},
    },
    {
        "id": "tendencia_parametro_piscina",
        "mensagem": "o pH da piscina da Maria vem subindo nas últimas visitas?",
        "tool_esperada": "pool_parameter_trend",
        "args_chave": {"client_name": "maria", "visit_count": 5},
    },
    {
        "id": "listar_piscinas_cliente",
        "mensagem": "quais piscinas a Maria tem e qual a mensalidade de cada?",
        "tool_esperada": "search_client_pools",
        "args_chave": {"client_name": "maria"},
    },
]
