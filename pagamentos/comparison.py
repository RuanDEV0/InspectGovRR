"""Comparação entre o ano mais recente e um ano anterior, no mesmo intervalo de meses.

Todos os números são cálculos do portal sobre os registros importados.
"""

from decimal import ROUND_HALF_UP, Decimal

from django.core.cache import cache
from django.db.models import Max, Sum
from django.shortcuts import render

from portal.errors import PUBLIC_ERRORS
from portal.formatting import MONTHS, brl, brl_compact, local_datetime, month_range, percentage
from portal.glossary import terms
from portal.modules import current_module

from .areas import NATURE_LABELS
from .models import Payment, PaymentMonth
from .selectors import CACHE_SECONDS, bar_width, data_version, label_nature, per_hundred, summary, year_filter
from .services import hot_months, local_today

GLOSSARY = ('pagamento', 'natureza', 'unidade', 'exercicio')
READ = 'Valores sem correção pela inflação. Uma diferença entre os anos não indica irregularidade.'
SHOWN_NATURES = 8
TENTH = Decimal('0.1')
# Aumente quando mudar o formato do resultado guardado em cache.
CACHE_FORMAT = 2


def change(current, previous):
    """Diferença entre os anos. Sem os dois valores, ou sem base positiva, não há percentual."""
    values = {'current': current, 'previous': previous, 'difference': None, 'percent': '', 'percent_value': None,
              'direction': ''}
    if current is None or previous is None:
        return values
    difference = current - previous
    values['difference'] = abs(difference)
    values['direction'] = 'a mais' if difference > 0 else 'a menos' if difference < 0 else ''
    if previous > 0:
        percent = (abs(difference) / previous * 100).quantize(TENTH, rounding=ROUND_HALF_UP)
        values['percent'], values['percent_value'] = percentage(percent), percent
    return values


def grouped(query, field, name):
    """Soma e nome por código, para casar os dois anos."""
    rows = query.values(field).annotate(name=Max(name), total=Sum('amount'))
    return {row[field]: row for row in rows}


def year_summary(periods):
    query = Payment.objects.filter(month__in=periods)
    return {
        **summary(query),
        'months': [row.total for row in periods],
        'natures': grouped(query, 'nature_code', 'nature_name'),
        'units': grouped(query, 'unit_code', 'unit_name'),
    }


def paired_rows(current, previous, codes, totals, label, official=lambda code, name: ''):
    """Uma linha por código, do maior para o menor valor em qualquer dos dois anos."""
    rows = []
    for code in codes:
        now, before = current.get(code), previous.get(code)
        rows.append({
            'code': code,
            'label': label(code, (now or before)['name']),
            'official': official(code, (now or before)['name']),
            **change(now['total'] if now else None, before['total'] if before else None),
            'current_share': per_hundred(now['total'], totals[0]) if now else None,
            'previous_share': per_hundred(before['total'], totals[1]) if before else None,
        })
    zero = Decimal(0)
    return sorted(rows, key=lambda row: (
        -max(row['current'] or zero, row['previous'] or zero), row['code'],
    ))


def only_in(units, other):
    rows = [{'label': row['name'], 'total': row['total']} for code, row in units.items() if code not in other]
    return sorted(rows, key=lambda row: (-row['total'], row['label']))


def compare_years(current_periods, previous_periods):
    now, before = year_summary(current_periods), year_summary(previous_periods)
    totals = (now['total'], before['total'])
    zero = Decimal(0)
    peak = max([*now['months'], *before['months'], zero])
    only_current, only_previous = only_in(now['units'], before['units']), only_in(before['units'], now['units'])
    return {
        'total': change(*totals),
        'count': {'current': now['count'], 'previous': before['count']},
        'payroll': {
            **change(now['payroll'], before['payroll']),
            'current_share': per_hundred(now['payroll'], now['total']),
            'previous_share': per_hundred(before['payroll'], before['total']),
        },
        'internal': change(now['internal'], before['internal']),
        'months': [
            {'name': MONTHS[index], **change(current, previous),
             'current_width': bar_width(current, peak), 'previous_width': bar_width(previous, peak)}
            for index, (current, previous) in enumerate(zip(now['months'], before['months']))
        ],
        'natures': paired_rows(
            now['natures'], before['natures'], now['natures'].keys() | before['natures'].keys(),
            totals, label_nature, lambda code, name: name if code in NATURE_LABELS else '',
        ),
        'units': paired_rows(
            now['units'], before['units'], now['units'].keys() & before['units'].keys(),
            totals, lambda code, name: name,
        ),
        'units_only_current': only_current,
        'units_only_previous': only_previous,
        'single_year_units': len(only_current) + len(only_previous),
    }


def month_names(first, last):
    """Nomes dos meses de ``first`` a ``last`` (1 a 12) e o verbo que os acompanha."""
    names = [MONTHS[number - 1] for number in range(first, last + 1)]
    return (', '.join(names[:-1]) + ' e ' + names[-1] if len(names) > 1 else names[0]), len(names) > 1


def period_limits(year, reference, closed, months):
    """Frases que explicam tudo o que ficou fora do intervalo comparado."""
    limits = []
    open_numbers = [row.month for row in PaymentMonth.published(year)[len(closed[year]):]]
    if open_numbers:
        names, plural = month_names(open_numbers[0], open_numbers[-1])
        limits.append(f'{names} de {year} fica{"m" if plural else ""} de fora por ainda '
                      f'não ter{"em" if plural else ""} coleta feita depois do fim do mês.')
    if months < len(closed[year]):
        names, plural = month_names(months + 1, len(closed[year]))
        limits.append(f'{names} de {year} fica{"m" if plural else ""} de fora porque {reference} só tem '
                      f'meses encerrados até {MONTHS[months - 1]}.')
    newer = [item for item in PaymentMonth.published_years() if item > year]
    if newer:
        limits.append(f'{", ".join(str(item) for item in newer)} ainda não tem mês encerrado para comparar.')
    if (year, months) in hot_months(local_today()):
        limits.append(f'{MONTHS[months - 1]} ainda pode receber lançamentos atrasados da fonte; '
                      'a diferença nesse mês pode mudar.')
    return limits


class ComparisonError(Exception):
    """A comparação pedida não pode ser montada."""

    def __init__(self, references, *, invalid):
        super().__init__()
        self.references, self.invalid = references, invalid

    @property
    def message(self):
        years = ', '.join(str(item) for item in self.references) + '.' if self.references else \
            'Nenhum ano está disponível agora.'
        return f'{PUBLIC_ERRORS["COMPARACAO-FILTRO"]["message"]} {years}'


def resolve_comparison(raw_year=None):
    """Escolhe o par de anos e os meses comparados. Usada pela página e pela API.

    ``raw_year`` é o ano de referência pedido (texto) ou ``None`` para o padrão.
    """
    year, closed = PaymentMonth.comparable_years()
    references = sorted((item for item in closed if year and item < year), reverse=True)
    reference = references[0] if references else None
    if raw_year is not None:
        reference = year_filter(raw_year)
        if reference is None or (references and reference not in references):
            raise ComparisonError(references, invalid=True)
    if not references:
        raise ComparisonError(references, invalid=False)

    months = min(len(closed[year]), len(closed[reference]))
    current_periods, previous_periods = closed[year][:months], closed[reference][:months]
    key = (f'pagamentos:comparar:v{CACHE_FORMAT}:{year}:{data_version(current_periods)}:'
           f'{reference}:{data_version(previous_periods)}')
    shown = current_periods + previous_periods
    return {
        'year': year, 'reference': reference, 'references': references, 'months': months,
        'data': cache.get_or_set(key, lambda: compare_years(current_periods, previous_periods), CACHE_SECONDS),
        'limits': period_limits(year, reference, closed, months),
        'collected_at': min(row.fetched_at for row in shown),
        'verified_at': min(row.verified_at or row.fetched_at for row in shown),
        'failed_update': PaymentMonth.objects.filter(year__in=(year, reference), failed_at__isnull=False).exists(),
    }


def amount_text(value, missing, share=None):
    if value is None:
        return missing
    return brl_compact(value) + (f' ({brl(share)} de cada R$ 100)' if share is not None else '')


def difference_text(item):
    """A diferença em palavras e, quando há base, o percentual."""
    if item['difference'] is None:
        return 'Sem base para calcular', ''
    if not item['direction']:
        return 'Mesmo valor nos dois anos', ''
    percent = f'{item["percent"]}%' if item['percent'] else ''
    return f'{brl_compact(item["difference"])} {item["direction"]}', percent


def compare_row(title, item, years, missing, details=()):
    """Uma linha com os dois valores e a diferença, pronta para components/ui/row.html."""
    sides = [
        f'{year}: {amount_text(item[side], missing, item.get(f"{side}_share"))}'
        for year, side in zip(years, ('current', 'previous'), strict=True)
    ]
    value, note = difference_text(item)
    return {'title': title, 'subtitle': ' · '.join([*details, *sides]), 'value': value, 'note': note}


def display_rows(data, years):
    """O resultado em linhas de tela. Os números continuam os de ``data``, que a API também usa."""
    missing_code, missing_year = 'Sem registros com este código', 'Sem registros neste ano'
    natures = [
        compare_row(row['label'], row, years, missing_code,
                    [text for text in (row['code'], row['official']) if text and text != row['label']])
        for row in data['natures']
    ]
    return {
        'group_rows': [
            compare_row('Folha de pagamento', data['payroll'], years, missing_year),
            compare_row('Parte paga a órgãos do próprio estado', data['internal'], years, missing_year),
        ],
        'month_rows': [
            {**compare_row(item['name'], item, years, missing_year),
             'current_width': item['current_width'], 'previous_width': item['previous_width']}
            for item in data['months']
        ],
        'nature_rows': natures[:SHOWN_NATURES],
        'nature_rest': natures[SHOWN_NATURES:],
        'unit_rows': [compare_row(row['label'], row, years, missing_code, [row['code']]) for row in data['units']],
    }


def compare_figures(data, year, reference):
    return [
        {'label': f'Total em {year}', 'value': data['total']['current'], 'kind': 'money'},
        {'label': f'Total em {reference}', 'value': data['total']['previous'], 'kind': 'money'},
        {'label': f'Pagamentos registrados em {year}', 'value': data['count']['current'], 'kind': 'count'},
        {'label': f'Pagamentos registrados em {reference}', 'value': data['count']['previous'], 'kind': 'count'},
    ]


def compare(request):
    context = {'glossary': terms(*GLOSSARY), 'unavailable_message': PUBLIC_ERRORS['DADOS-004']['message']}
    try:
        result = resolve_comparison(request.GET['ano'] if 'ano' in request.GET else None)
    except ComparisonError as exc:
        context.update(year=None, references=exc.references)
        if exc.invalid:
            context['filter_error'] = exc.message
            return render(request, 'pagamentos/compare.html', context, status=400)
        return render(request, 'pagamentos/compare.html', context)
    year, reference, months = result['year'], result['reference'], result['months']
    updated_at = local_datetime(result['collected_at'])
    context.update({
        **result,
        **display_rows(result['data'], (year, reference)),
        'period': month_range(year, 1, months),
        'previous_period': month_range(reference, 1, months),
        'updated_at': updated_at,
        'warning': f'{PUBLIC_ERRORS["DADOS-003"]["message"]} {updated_at}.' if result['failed_update'] else '',
        'figures': compare_figures(result['data'], year, reference),
        'read': READ,
        'how': {
            'source_name': current_module('pagamentos').official,
            'updated_at': updated_at, 'verified_at': local_datetime(result['verified_at']),
        },
        'nav': [('Total', 'total'), ('Folha', 'folha'), ('Mês a mês', 'meses'), ('Tipos de despesa', 'despesas'),
                ('Órgãos', 'orgaos'), ('Como ler', 'como-ler')],
    })
    return render(request, 'pagamentos/compare.html', context)
