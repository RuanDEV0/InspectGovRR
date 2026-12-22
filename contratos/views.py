import unicodedata
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db.models import Sum
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils.text import Truncator

from portal.errors import PUBLIC_ERRORS
from portal.formatting import br_date, brl, brl_compact, local_datetime
from portal.glossary import terms
from portal.modules import current_module
from portal.pagination import nearest_page

from .mappers import extended
from .models import Contract, ContractDetail, ContractSnapshot
from .services import local_today

LIST_LIMIT = 50
SHOWN_SUPPLIERS = 10
HIGHLIGHTED_AGENCIES = 6
EXPIRING_DAYS = 90
EXPIRING_HIGHLIGHTS = 6
EXPIRING_PAGE_SIZE = 20
READ = 'Números para fazer perguntas, não para acusar.'
SUPPLIER_READ = 'Um contrato que cresce nem sempre é um problema.'
# Campos que a lista de vencimentos mostra; o restante do contrato não é carregado.
EXPIRING_FIELDS = (
    'contract_id', 'supplier_id', 'supplier_name', 'agency_name', 'number', 'subject', 'end', 'contracted', 'sei_url',
)
DEFAULT_SORT = 'valor'
FILTER_PARAMS = ('busca', 'orgao', 'ordem')
RECEITA_CNPJ_URL = 'https://solucoes.receita.fazenda.gov.br/Servicos/cnpjreva/Cnpjreva_Solicitacao.asp?cnpj={}'
SORTS = {
    'valor': 'Maior valor em contratos',
    'orgaos': 'Atende mais órgãos',
    'contratos': 'Mais contratos',
}


def _folded(value):
    decomposed = unicodedata.normalize('NFKD', value.casefold())
    return ''.join(char for char in decomposed if not unicodedata.combining(char))


def _percent_label(value):
    # Percentuais do snapshot têm uma casa decimal: "70.0" vira "70%", "6.3" vira "6,3%".
    value = str(value)
    return (value[:-2] if value.endswith('.0') else value).replace('.', ',') + '%'


def _count_label(count, singular, plural):
    return f'{count} {singular if count == 1 else plural}'


def _with_query(url, params, fragment=''):
    return url + (f'?{urlencode(params)}' if params else '') + fragment


def _snapshot_context(snapshot):
    return {
        'snapshot': snapshot, 'year': snapshot.fiscal_year,
        'period_label': f'Contratos com vigência em {snapshot.fiscal_year}',
        'updated_at': local_datetime(snapshot.updated_at),
    }


def _expiring(year, today, agency_code=''):
    contracts = Contract.objects.filter(
        fiscal_year=year, situation='Ativo', end__gte=today, end__lte=today + timedelta(days=EXPIRING_DAYS),
    )
    return contracts.filter(agency_code=agency_code) if agency_code else contracts


def _days_left_label(end, today):
    days = (end - today).days
    return {0: 'Vence hoje', 1: 'Vence amanhã'}.get(days, f'Vence em {days} dias')


def _present_expiring(contract, today):
    return {
        'contract': contract, 'end_label': br_date(contract.end),
        'days_left_label': _days_left_label(contract.end, today),
    }


def _sort_key(order):
    if order == 'orgaos':
        return lambda row: (-row['agency_count'], -Decimal(row['scope']['contracted']), row['name'])
    if order == 'contratos':
        return lambda row: (-row['scope']['contracts'], -Decimal(row['scope']['contracted']), row['name'])
    return lambda row: (-Decimal(row['scope']['contracted']), row['name'])


def _present_supplier(row, agency_code=''):
    scope = next((link for link in row['agencies'] if link['code'] == agency_code), None) if agency_code else None
    return {
        **row,
        'document_label': f'CNPJ {row["document"]}' if row['cnpj'] else f'Pessoa física · CPF {row["document"]}',
        'scope': scope or {'contracted': row['contracted'], 'contracts': row['contracts']},
        'scope_percent_label': _percent_label(scope['percent']) if scope else '',
        'receita_url': RECEITA_CNPJ_URL.format(row['cnpj']) if row['cnpj'] else '',
        'paid_exceeds': Decimal(row['paid']) > Decimal(row['contracted']),
    }


def _filter_suppliers(rows, agency_code, query):
    if agency_code:
        rows = [row for row in rows if any(link['code'] == agency_code for link in row['agencies'])]
    if query:
        folded, digits = _folded(query), ''.join(char for char in query if char.isdigit())
        rows = [row for row in rows
                if folded in _folded(row['name']) or (len(digits) >= 4 and digits in row['cnpj'])]
    return rows


def _share_width(value, total):
    """Largura de uma barra de 0 a 100. É desenho: o valor é escrito ao lado."""
    if total <= 0:
        return ''
    return str(min(max(value / total * 100, Decimal('0')), Decimal('100')).quantize(Decimal('0.1')))


def _supplier_row(row, query_string, *, filtered_by_agency):
    contracted, paid = Decimal(row['contracted']), Decimal(row['paid'])
    if filtered_by_agency:
        details = [
            f'{_count_label(row["scope"]["contracts"], "contrato", "contratos")} neste órgão '
            f'({row["scope_percent_label"]} do total)',
            f'no estado todo: {_count_label(row["contracts"], "contrato", "contratos")}, {brl_compact(contracted)}',
        ]
    else:
        agencies = _count_label(row['agency_count'], 'órgão', 'órgãos')
        if row['area_count'] > 1:
            agencies += f' de {row["area_count"]} áreas'
        details = [_count_label(row['contracts'], 'contrato', 'contratos'), agencies]
    note = f'pago{" no estado" if filtered_by_agency else ""}: {brl_compact(paid)}'
    if row['paid_exceeds']:
        note += ', acima do registrado'
    url = reverse('contratos:supplier', args=[row['id']])
    return {
        'position': row['position'], 'title': row['name'], 'subtitle': ' · '.join([row['document_label'], *details]),
        'value': brl_compact(row['scope']['contracted']), 'note': note,
        'width': '' if filtered_by_agency else _share_width(paid, contracted),
        'url': f'{url}?{query_string}' if query_string else url,
    }


def _agency_rows(agencies):
    """Um órgão por linha, com o maior fornecedor; o filtro por órgão abre a divisão inteira."""
    return [
        {
            'title': agency['name'],
            'subtitle': f'Maior fornecedor: {agency["top"][0]["name"]} · '
                        f'{_count_label(agency["contracts"], "contrato", "contratos")}, '
                        f'{brl(agency["contracted"])}',
            'value': _percent_label(agency['top'][0]['percent']), 'width': str(agency['top'][0]['percent']),
            'url': f'?orgao={agency["code"]}#fornecedores',
        }
        for agency in agencies if agency['top']
    ]


def _share_rows(agency):
    """A divisão de um órgão: os maiores fornecedores e a soma dos demais."""
    rows = [
        {'title': row['name'], 'subtitle': brl(row['contracted']), 'value': _percent_label(row['percent']),
         'width': str(row['percent']), 'url': reverse('contratos:supplier', args=[row['supplier']])}
        for row in agency['top']
    ]
    others = agency['others']
    if others:
        rows.append({
            'title': f'Outros {_count_label(others["count"], "fornecedor", "fornecedores")}',
            'subtitle': brl(others['contracted']), 'value': _percent_label(others['percent']),
            'width': str(others['percent']), 'tone': 'muted', 'url': '',
        })
    return [{'tone': 'blue', **row} for row in rows]


def _expiring_row(contract, today):
    subject = Truncator(contract.subject).words(14)
    details = [f'{_days_left_label(contract.end, today)} ({br_date(contract.end)})', contract.agency_name, subject]
    return {
        'title': contract.supplier_name, 'subtitle': ' · '.join(text for text in details if text),
        'value': brl_compact(contract.contracted),
        'url': reverse('contratos:supplier', args=[contract.supplier_id]),
    }


def _history_rows(history):
    largest_paid = max((Decimal(row['paid']) for row in history), default=Decimal('0'))
    return [
        {
            'title': str(row['year']),
            'subtitle': f'{_count_label(row["contracts"], "contrato", "contratos")} · '
                        f'maior contrato: {brl_compact(row["largest"])} · pago: {brl(row["paid"])}',
            'value': brl_compact(row['paid']), 'width': _share_width(Decimal(row['paid']), largest_paid),
        }
        for row in history
    ]


def _money_path(summary):
    """Do combinado ao pago: a barra em partes e os três valores."""
    contracted, liquidated, paid = (Decimal(summary[key]) for key in ('contracted', 'liquidated', 'paid'))
    paid_width = Decimal(_share_width(paid, contracted) or 0)
    checked_width = Decimal(_share_width(liquidated, contracted) or 0)
    share = (paid / contracted * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP) if contracted > 0 else None
    note = f'Cerca de {_percent_label(share)} do combinado' if share is not None else ''
    return {
        'parts': [{'width': str(paid_width)}, {'width': str(max(checked_width - paid_width, Decimal('0')))}],
        'label': f'Barra do valor combinado: {paid_width}% pago, {checked_width}% conferido.'.replace('.', ',', 2),
        'figures': [
            {'label': 'Combinado', 'value': contracted, 'kind': 'money'},
            {'label': 'Conferido', 'value': liquidated, 'kind': 'money'},
            {'label': 'Pago', 'value': paid, 'kind': 'money', 'note': note},
        ],
    }


def _filter_chips(filters, agency_name):
    labels = {
        'busca': f'Busca: {filters.get("busca", "")}', 'orgao': agency_name,
        'ordem': SORTS.get(filters.get('ordem'), ''),
    }
    reset = reverse('contratos:index')
    return [
        {'label': labels[key],
         'url': _with_query(reset, {name: value for name, value in filters.items() if name != key}, '#fornecedores')}
        for key in FILTER_PARAMS if key in filters
    ]


def index(request):
    snapshot = ContractSnapshot.objects.first()
    context = {
        'glossary': terms('contrato', 'vigencia', 'aditivo', 'liquidacao', 'pagamento', 'credor'),
        'no_snapshot_message': PUBLIC_ERRORS['DADOS-001']['message'],
    }
    if not snapshot:
        return render(request, 'contratos/index.html', context)

    agencies = snapshot.agencies
    agency_code = request.GET.get('orgao', '').strip()
    if agency_code not in {agency['code'] for agency in agencies}:
        agency_code = ''
    order = request.GET.get('ordem', DEFAULT_SORT)
    if order not in SORTS:
        order = DEFAULT_SORT
    query = request.GET.get('busca', '').strip()[:80]

    rows = sorted(
        (_present_supplier(row, agency_code) for row in _filter_suppliers(snapshot.suppliers, agency_code, query)),
        key=_sort_key(order),
    )
    for position, row in enumerate(rows, 1):
        row['position'] = position
    filters = {'busca': query, 'orgao': agency_code, 'ordem': order if order != DEFAULT_SORT else ''}
    filters = {key: value for key, value in filters.items() if value}
    query_string = urlencode(filters)
    suppliers = [
        _supplier_row(row, query_string, filtered_by_agency=bool(agency_code)) for row in rows[:LIST_LIMIT]
    ]

    selected = next((agency for agency in agencies if agency['code'] == agency_code), None)
    today = local_today()
    expiring = _expiring(snapshot.fiscal_year, today, agency_code)
    expiring_count = expiring.count()
    history = _history_rows(snapshot.history)
    updated_at = local_datetime(snapshot.updated_at)
    context.update({
        **_snapshot_context(snapshot), 'summary': snapshot.summary,
        'period': _snapshot_context(snapshot)['period_label'],
        'money_path': _money_path(snapshot.summary),
        'query_string': query_string,
        'chips': _filter_chips(filters, selected['name'] if selected else ''),
        'clear_url': reverse('contratos:index') if filters else '',
        'agency_options': sorted(agencies, key=lambda agency: agency['name']),
        'selected_agency': selected,
        'selected_summary': (
            f'Este órgão soma {brl(selected["contracted"])} em '
            f'{_count_label(selected["contracts"], "contrato", "contratos")} com '
            f'{_count_label(selected["supplier_count"], "fornecedor", "fornecedores")}.'
        ) if selected else '',
        'agency_rows': _share_rows(selected) if selected else _agency_rows(agencies[:HIGHLIGHTED_AGENCIES]),
        'suppliers': suppliers[:SHOWN_SUPPLIERS],
        'more_suppliers': suppliers[SHOWN_SUPPLIERS:],
        'result_count_label': f'{len(suppliers)} de {_count_label(len(rows), "fornecedor", "fornecedores")}',
        'sorts': SORTS.items(), 'order': order, 'agency_code': agency_code, 'query': query,
        'reset_url': reverse('contratos:index'),
        'expiring_count': expiring_count,
        'expiring_count_label': _count_label(expiring_count, 'contrato', 'contratos'),
        'expiring_total': expiring.aggregate(total=Sum('contracted'))['total'],
        'expiring_url': _with_query(reverse('contratos:expiring'), {'orgao': agency_code} if agency_code else {}),
        'expiring': [_expiring_row(contract, today) for contract in
                     expiring.only(*EXPIRING_FIELDS).order_by('-contracted', 'contract_id')[:EXPIRING_HIGHLIGHTS]],
        'history': history,
        'read': READ,
        'how': {'source_name': current_module('contratos').official, 'updated_at': updated_at},
        'nav': [item for item in (
            ('Resumo', 'resumo'),
            ('Fornecedores', 'fornecedores'),
            ('Por órgão', 'orgaos'),
            ('Vencendo', 'vencendo') if expiring_count else None,
            ('Ano a ano', 'anos') if history else None,
            ('Como ler', 'como-ler'),
        ) if item],
    })
    return render(request, 'contratos/index.html', context)


def _growth_label(contract):
    if not contract.original or contract.original <= 0:
        return ''
    ratio = contract.contracted / contract.original
    if ratio >= 2:
        return f'{ratio:.1f}'.replace('.', ',') + '× o valor assinado'
    increase = ((ratio - 1) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
    # Diferenças de centavos arredondam para 0% e não merecem destaque.
    return f'+{increase}% sobre o valor assinado' if increase > 0 else ''


def _present_contract(contract, detail):
    paid_share = contract.paid / contract.contracted * 100 if contract.contracted > 0 else Decimal('0')
    return {
        'contract': contract, 'growth': _growth_label(contract),
        'paid_bar': str(min(max(paid_share, Decimal('0')), Decimal('100')).quantize(Decimal('0.1'))),
        'paid_label': f'{paid_share.quantize(Decimal("1"), rounding=ROUND_HALF_UP)}%',
        'paid_exceeds': contract.paid > contract.contracted,
        'start_label': br_date(contract.start), 'end_label': br_date(contract.end),
        'original_end_label': br_date(contract.original_end) if extended(contract.end, contract.original_end) else '',
        'collected': detail is not None,
        'inspectors': detail.inspectors if detail else [],
        'additives': [{
            **additive, 'date_label': br_date(additive['date']),
            'period_label': f'{br_date(additive["start"])} a {br_date(additive["end"])}' if additive['end'] else '',
        } for additive in (detail.additives if detail else [])],
    }


def _supplier_figures(row, additive_count):
    contracts = _count_label(row['contracts'], 'contrato', 'contratos')
    agencies = _count_label(row['agency_count'], 'órgão', 'órgãos')
    areas = f' de {row["area_count"]} áreas' if row['area_count'] > 1 else ''
    changes = (f'{_count_label(additive_count, "mudança registrada", "mudanças registradas")} depois da assinatura'
               if additive_count else 'Valor somado por mudanças depois da assinatura')
    return [
        {'label': 'Contratado', 'value': row['contracted'], 'kind': 'money',
         'note': f'{contracts} com {agencies}{areas}'},
        {'label': 'Já pago', 'value': row['paid'], 'kind': 'money',
         'note': 'Pagamentos de todos os anos desses contratos'},
        {'label': 'Aditivos', 'value': row['additives'], 'kind': 'money', 'note': changes},
    ]


def _dependency_rows(agencies):
    return [
        {'title': link['name'],
         'subtitle': f'{_count_label(link["contracts"], "contrato", "contratos")} · {brl(link["contracted"])}',
         'value': _percent_label(link['percent']), 'width': str(link['percent']), 'tone': 'blue',
         'url': _with_query(reverse('contratos:index'), {'orgao': link['code']}, '#fornecedores')}
        for link in agencies
    ]


def supplier(request, supplier_id):
    snapshot = ContractSnapshot.objects.only('fiscal_year', 'updated_at', 'suppliers').first()
    row = next((row for row in snapshot.suppliers if row['id'] == supplier_id), None) if snapshot else None
    if row is None:
        raise Http404('Fornecedor não encontrado nos contratos deste ano.')
    contracts = list(Contract.objects.filter(fiscal_year=snapshot.fiscal_year, supplier_id=supplier_id)
                     .order_by('-contracted', 'contract_id'))
    details = ContractDetail.objects.in_bulk([contract.contract_id for contract in contracts])
    presented = [_present_contract(contract, details.get(contract.contract_id)) for contract in contracts]
    back_params = {key: request.GET[key] for key in FILTER_PARAMS if request.GET.get(key)}
    present = _present_supplier(row)
    context = _snapshot_context(snapshot)
    return render(request, 'contratos/supplier.html', {
        **context,
        'row': present,
        'figures': _supplier_figures(present, sum(len(contract['additives']) for contract in presented)),
        'agency_rows': _dependency_rows(row['agencies']),
        'contracts': presented,
        'collected_count': sum(1 for contract in presented if contract['collected']),
        'back_url': _with_query(reverse('contratos:index'), back_params, '#fornecedores'),
        'glossary': terms('contrato', 'vigencia', 'aditivo', 'fiscal', 'processo_sei', 'pagamento'),
        'read': SUPPLIER_READ,
        'how': {'source_name': current_module('contratos').official, 'updated_at': context['updated_at']},
        'nav': [('Resumo', 'resumo'), ('Por órgão', 'orgaos'), ('Contratos', 'contratos'), ('Como ler', 'como-ler')],
    })


def expiring(request):
    snapshot = ContractSnapshot.objects.only('fiscal_year', 'updated_at', 'agencies').first()
    today = local_today()
    context = {
        'rows': [], 'agency': None, 'updated_at': '', 'total_count': 0,
        'period_label': f'Próximos {EXPIRING_DAYS} dias a partir de {br_date(today)}',
        'back_url': reverse('contratos:index'),
        'glossary': terms('vigencia', 'aditivo', 'processo_sei'),
        'has_data': bool(snapshot), 'no_snapshot_message': PUBLIC_ERRORS['DADOS-001']['message'],
    }
    if snapshot:
        agency = next((agency for agency in snapshot.agencies if agency['code'] == request.GET.get('orgao')), None)
        contracts = (_expiring(snapshot.fiscal_year, today, agency['code'] if agency else '')
                     .only(*EXPIRING_FIELDS).order_by('end', '-contracted', 'contract_id'))
        page = nearest_page(Paginator(contracts, EXPIRING_PAGE_SIZE), request.GET.get('pagina'))
        filters = {'orgao': agency['code']} if agency else {}
        address = reverse('contratos:expiring')
        context.update({
            'agency': agency, 'updated_at': local_datetime(snapshot.updated_at),
            'rows': [_present_expiring(contract, today) for contract in page],
            'page': page, 'total_count': page.paginator.count,
            'previous_url': _with_query(address, {**filters, 'pagina': page.previous_page_number()})
            if page.has_previous() else '',
            'next_url': _with_query(address, {**filters, 'pagina': page.next_page_number()})
            if page.has_next() else '',
            'how': {'source_name': current_module('contratos').official,
                    'updated_at': local_datetime(snapshot.updated_at)},
        })
    context['count_label'] = _count_label(context['total_count'], 'contrato', 'contratos')
    return render(request, 'contratos/expiring.html', context)
