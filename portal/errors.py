"""Mensagens públicas de erro; detalhes técnicos ficam nos logs protegidos."""

PUBLIC_ERRORS = {
    'ENTRADA-001': {'message': 'Selecione um ano e um mês válidos para consultar.'},
    'PAGAMENTOS-FILTRO': {'message': 'Escolha um ano, mês, órgão ou tipo de despesa disponível.'},
    'COMPARACAO-FILTRO': {'message': 'Escolha um dos anos disponíveis para comparar:'},
    'DADOS-001': {'message': 'Ainda não há dados importados para este período.'},
    'DADOS-002': {'message': 'Não há registros neste recorte dos dados importados.'},
    'DADOS-003': {'message': 'A última atualização não foi concluída. Você está vendo os dados de'},
    'DADOS-004': {'message': 'Ainda não há dois anos com meses encerrados para comparar.'},
    'DIARIAS-ANO': {'message': 'Selecione um ano válido para consultar.'},
    'DIARIAS-FILTRO': {'message': 'Selecione um filtro válido para consultar.'},
    'DIARIAS-LUGAR': {'message': 'Não encontramos esse lugar neste exercício. Escolha outro no mapa ou na lista.'},
    'DIARIAS-VER': {'message': 'Não encontramos essa visão. Mostramos os motivos das viagens.'},
    'NAVEGACAO-404': {
        'title': 'Não encontramos esta página ou registro.',
        'message': 'Confira o endereço ou volte ao início para escolher outro assunto.',
    },
    'SISTEMA-500': {
        'title': 'Não foi possível abrir esta página agora.',
        'message': 'Tente novamente em alguns instantes.',
    },
}
