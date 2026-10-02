"""Bateria de mensagens típicas/ambíguas de técnico de piscina, cada uma
com a tool esperada e os argumentos-chave mínimos que ela deveria
extrair corretamente. Usado para comparar diferentes modelos LLM no
mesmo conjunto de decisões de tool-calling (ver eval/run_comparacao.py).

`args_chave`: apenas os campos que realmente importam checar (não é
preciso bater 100% com o dict — checklist parcial, por exemplo, já é
aceitável desde que os valores extraídos estejam corretos).
"""

CASOS = [
    {
        "id": "registro_direto_completo",
        "mensagem": "registra visita do joão, ph 7.2, cloro 1.5, troquei o filtro",
        "tool_esperada": "registrar_visita",
        "args_chave": {
            "checklist": {"ph": 7.2, "cloro_livre": 1.5},
        },
    },
    {
        "id": "registro_informal_abreviado",
        "mensagem": "acabei de fazer a piscina da maria, ph tá 7.4",
        "tool_esperada": "registrar_visita",
        "args_chave": {"checklist": {"ph": 7.4}},
    },
    {
        "id": "agendamento_simples",
        "mensagem": "marca uma visita pra próxima terça, dia 6 de outubro, às 9h",
        "tool_esperada": "agendar_visita",
        "args_chave": {},  # data exata varia, só confere a tool certa
    },
    {
        "id": "agendamento_recorrente",
        "mensagem": "quero agendar visita toda semana a partir de segunda, sempre nesse mesmo horário",
        "tool_esperada": "agendar_visita",
        "args_chave": {"recorrencia_tipo": "semanal"},
    },
    {
        "id": "cadastro_cliente_novo",
        "mensagem": "novo cliente: Carlos Pereira, telefone 11 98888-7777",
        "tool_esperada": "cadastrar_cliente",
        "args_chave": {"nome": "Carlos Pereira"},
    },
    {
        "id": "consulta_cobranca_pendente",
        "mensagem": "quais cobranças tão pendentes?",
        "tool_esperada": "consultar_cobrancas_pendentes",
        "args_chave": {},
    },
    {
        "id": "cobranca_valor_especifico",
        "mensagem": "gera uma cobrança de 150 reais pro joão",
        "tool_esperada": "cobrar_cliente",
        "args_chave": {"valor": 150},
    },
    {
        "id": "relatorio_faturamento",
        "mensagem": "quanto eu faturei esse mês?",
        "tool_esperada": "relatorio_consumo_produtos",
        "args_chave": {},
    },
    {
        "id": "relatorio_consumo_filtrado",
        "mensagem": "quanto cloro eu usei na casa da maria nos últimos 15 dias?",
        "tool_esperada": "relatorio_consumo_produtos",
        "args_chave": {"dias": 15, "cliente_nome": "maria"},
    },
    {
        "id": "sugestao_dosagem",
        "mensagem": "os parâmetros da piscina do joão tão bons?",
        "tool_esperada": "sugerir_dosagem",
        "args_chave": {},
    },
    {
        "id": "gerenciar_assinatura",
        "mensagem": "quero trocar o cartão da minha assinatura",
        "tool_esperada": "gerenciar_assinatura",
        "args_chave": {},
    },
    {
        "id": "conectar_pagamentos",
        "mensagem": "como eu faço pra receber pagamento dos meus clientes?",
        "tool_esperada": "conectar_pagamentos",
        "args_chave": {},
    },
    {
        "id": "ambiguo_visita_vs_agenda",
        # Ambíguo de propósito: pode soar como "registrar" (passado) mas
        # é claramente uma intenção futura — testa se o modelo não
        # confunde registrar_visita com agendar_visita.
        "mensagem": "amanhã de manhã vou na piscina do joão, pode anotar aí",
        "tool_esperada": "agendar_visita",
        "args_chave": {},
    },
    {
        "id": "ambiguo_relatorio_vs_cobranca_pendente",
        # Ambíguo: "quanto falta receber" pode confundir com cobranças
        # pendentes (lista) vs relatório de faturamento (já recebido).
        "mensagem": "quanto ainda falta eu receber dos clientes?",
        "tool_esperada": "consultar_cobrancas_pendentes",
        "args_chave": {},
    },
    {
        "id": "linguagem_muito_informal",
        "mensagem": "opa acabei de sair da casa do seu joao, ta tudo em ordem, ph deu certin uns 7.3",
        "tool_esperada": "registrar_visita",
        "args_chave": {"checklist": {"ph": 7.3}},
    },
]
