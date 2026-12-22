from decimal import Decimal, ROUND_HALF_UP

from django.shortcuts import render

from portal.errors import PUBLIC_ERRORS
from portal.formatting import brl, brl_compact, local_datetime, month_range
from portal.glossary import terms
from portal.modules import current_module
from unidades.models import Unit

from .models import RevenueSnapshot
from .services import current_period

CENT = Decimal('0.01')


def _origin(acronym, name):
    """Só há explicação específica para quem tem composição conhecida; o resto vai em "Como ler"."""
    if 'DETRAN' in f'{acronym} {name}'.upper():
        return 'Pode incluir taxas de licenciamento, multas e serviços de habilitação.'
    if 'TESOURO' in name.upper():
        return 'É o caixa central do governo: recebe a maior parte dos impostos, como ICMS e IPVA, e repasses federais.'
    return ''


def _shares(amounts):
    """Parte de cada um na soma da lista. Com valor negativo não há "parte de um todo"."""
    total = sum(amounts, Decimal('0'))
    if total <= 0 or any(amount < 0 for amount in amounts):
        return []
    return [(amount * 100 / total).quantize(CENT, rounding=ROUND_HALF_UP) for amount in amounts]


def index(request):
    snapshot = RevenueSnapshot.objects.first()
    context = {
        'glossary': terms('receita', 'tesouro', 'unidade', 'fundo'), 'rows': [],
        'no_data_message': PUBLIC_ERRORS['DADOS-001']['message'],
    }
    if not snapshot or not snapshot.rows:
        return render(request, 'receita_arrecadada/index.html', context)

    codes = [row['unit_code'] for row in snapshot.rows]
    acronyms = dict(Unit.objects.filter(code__in=codes).values_list('code', 'acronym'))
    amounts = [Decimal(row['amount']) for row in snapshot.rows]
    shares = _shares(amounts)
    rows = []
    for index_, (row, amount) in enumerate(zip(snapshot.rows, amounts)):
        acronym = (acronyms.get(row['unit_code']) or '').strip(' ,')
        details = [acronym] if acronym and acronym != row['unit_name'] else []
        if shares and len(amounts) > 1:
            details.append(f'{brl(shares[index_])} de cada R$ 100')
        rows.append({
            'name': row['unit_name'], 'subtitle': ' · '.join(details), 'value': brl_compact(amount),
            'exact': brl(amount), 'origin': _origin(acronym, row['unit_name']),
        })

    size = len(rows)
    if size == 1:
        title = 'Quanto recebeu o único órgão ou fundo da lista'
        read = 'É o órgão ou fundo que mais recebeu no período, não o total do estado.'
        limit_title = 'Por que só um nome'
    else:
        title = (f'De cada R$ 100 destes {size} órgãos e fundos' if shares
                 else f'Quanto recebeu cada um dos {size} órgãos e fundos')
        read = f'São os {size} órgãos e fundos que mais receberam no período, não o total do estado.'
        limit_title = f'Por que só {size}'
    period = month_range(snapshot.fiscal_year, snapshot.month_start, snapshot.month_end)
    updated_at = local_datetime(snapshot.updated_at)
    year, _, month = current_period()
    context.update({
        'rows': rows,
        'limit_title': limit_title,
        'total': brl_compact(sum(amounts, Decimal('0'))),
        'title': title,
        # Com um só nome não há divisão: nem barra nem marca colorida.
        'parts': [{'width': str(share)} for share in shares] if size > 1 else [],
        'period': period,
        'updated_at': updated_at,
        'status': '' if (snapshot.fiscal_year, snapshot.month_end) == (year, month) else 'Último período disponível',
        'read': read,
        'how': {'source_name': current_module('receita_arrecadada').official, 'updated_at': updated_at},
        'nav': [('Divisão', 'divisao'), ('Como ler', 'como-ler')],
    })
    return render(request, 'receita_arrecadada/index.html', context)
