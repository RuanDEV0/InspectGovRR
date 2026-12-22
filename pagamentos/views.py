from calendar import monthrange
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlencode

from django.core.cache import cache
from django.core.paginator import Paginator
from django.db.models import Count, Max, Sum
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from portal.errors import PUBLIC_ERRORS
from portal.formatting import LOCAL_TIME_ZONE, MONTHS, brl, brl_compact, count, local_datetime, month_range
from portal.glossary import terms
from portal.modules import current_module
from portal.pagination import nearest_page

from .areas import AREAS, AREA_YEAR, NATURE_LABELS
from .models import Payment, PaymentMonth
from .selectors import (
    ALL_UNITS,
    CACHE_SECONDS,
    CENT,
    EVERYTHING,
    OTHER,
    UNCLASSIFIED,
    apply_area,
    bar_width,
    company_totals,
    data_version,
    label_nature,
    largest,
    monthly_totals,
    nature_totals,
    per_hundred,
    summary,
    unit_names,
    unit_totals,
    year_filter,
)

GLOSSARY = ('pagamento', 'unidade', 'natureza', 'credor')
READ = 'Um valor alto, sozinho, não indica irregularidade.'
OTHER_TITLE = 'Demais órgãos'
EVERY_TITLE = 'Estado inteiro'
RECORDS = 'registros'
RECENT = 'recentes'
PAGE_SIZE = 15
SHOWN_ROWS = 6
SHOWN_SLICES = 4
TOP_PAYMENTS = 10
TOP_RECIPIENTS = 8
# Aumente quando mudar o formato do resumo guardado em cache.
CACHE_FORMAT = 2


def choices_url(params, **changes):
    query = {**params, **changes}
    return '?' + urlencode({key: value for key, value in query.items() if value not in (None, '')})


def short_filter(value):
    return bool(value) and len(value) <= 20 and value.isascii() and value.isdecimal()


def area_title(area):
    if area in AREAS:
        return AREAS[area][0]
    return OTHER_TITLE if area == OTHER else ''


def area_of(unit):
    return next((key for key, (_, codes) in AREAS.items() if unit in codes), OTHER)


def plural(number, singular, several):
    return f'{count(number)} {singular if number == 1 else several}'


def share_rows(items, total, noun=''):
    """Linhas de uma divisão, com quanto de cada R$ 100 do recorte vai para cada parte.

    Com alguma soma negativa, as partes não repartem o total: nenhuma linha leva parte nem barra.
    """
    shared = all(item['total'] is None or item['total'] >= 0 for item in items)
    rows = []
    for item in items:
        share = per_hundred(item['total'], total) if shared else None
        details = [f'{brl(share)} de cada R$ 100{noun}'] if share is not None else []
        rows.append({
            **item,
            'share': share,
            'subtitle': ' · '.join(details + item['details']),
            'value': 'Sem registros no período' if item['total'] is None else brl_compact(item['total']),
            'width': '' if share is None else str(share),
        })
    return rows


def area_rows(units, total, params):
    """As três áreas e os demais órgãos, somados a partir de uma única consulta por órgão."""
    sums = {row['unit_code']: row['total'] for row in units}
    groups = [(key, title, [code for code in codes if code in sums]) for key, (title, codes) in AREAS.items()]
    others = [code for code in sums if code not in ALL_UNITS]
    if others:
        groups.append((OTHER, OTHER_TITLE, others))
    return share_rows([
        {
            'key': key, 'title': title,
            'total': sum(sums[code] for code in codes) if codes else None,
            'details': [plural(len(codes), 'órgão', 'órgãos')] if codes else [],
            'url': choices_url(params, area=key) + '#resumo' if codes else '',
        }
        for key, title, codes in groups
    ], total)


def unit_rows(units, total, params, noun=''):
    return share_rows([
        {'key': row['unit_code'], 'title': row['name'], 'total': row['total'], 'details': [],
         'url': choices_url(params, orgao=row['unit_code']) + '#resumo'}
        for row in units
    ], total, noun)


def nature_rows(natures, total, params, noun=''):
    items = []
    for row in natures:
        code, name = row['nature_code'], row['name']
        key = code or UNCLASSIFIED
        official = name if code in NATURE_LABELS and name != NATURE_LABELS[code] else ''
        items.append({
            'key': key, 'title': label_nature(code, name), 'total': row['total'],
            'details': [text for text in (code, official) if text],
            'url': choices_url(params, despesa=key) + '#registros',
        })
    return share_rows(items, total, noun)


def recipient_rows(who, params):
    most = who[0]['total'] if who else Decimal(0)
    return [
        {**row, 'title': row['creditor_name'], 'subtitle': plural(row['count'], 'pagamento', 'pagamentos'),
         'value': brl_compact(row['total']), 'width': bar_width(row['total'], most),
         'url': choices_url(params, credor=row['creditor_name']) + '#registros'}
        for row in who
    ]


def month_rows(months, partial_month):
    rows = [
        {'title': item['name'], 'value': brl_compact(item['total']), 'width': item['width']} for item in months
    ]
    if rows and partial_month:
        rows[-1].update(subtitle='mês em andamento', tone='muted')
    return rows


def month_bars(query, last):
    sums = monthly_totals(query)
    peak = max(sums.values(), default=Decimal(0))
    return [
        {'name': MONTHS[number - 1], 'total': sums.get(number, Decimal(0)),
         'width': bar_width(sums.get(number, Decimal(0)), peak), 'peak': peak > 0 and sums.get(number) == peak}
        for number in range(1, last + 1)
    ]


def scope_summary(period_query, area, unit, period):
    """Números de um recorte. Todos são cálculos do portal."""
    area_query = apply_area(period_query, area)
    query = area_query.filter(unit_code=unit) if unit else area_query
    sums = summary(query)
    if not sums['count']:
        return None
    total = sums['total']
    months = month_bars(query, period['last_month']) if period['month'] is None else []
    # A parte do estado só faz sentido quando o recorte não é o próprio estado inteiro.
    state_total = None
    if unit or area not in ('', EVERYTHING):
        state_total = period_query.aggregate(total=Sum('amount'))['total']
    return {
        'total': total,
        'count': sums['count'],
        'days': period['days'],
        'per_day': (total / period['days']).quantize(CENT, rounding=ROUND_HALF_UP),
        'of_state': per_hundred(total, state_total),
        'payroll': sums['payroll'],
        'payroll_share': per_hundred(sums['payroll'], total),
        'internal': sums['internal'],
        'months': months,
        'peak_month': next((row for row in months if row['peak']), None),
        'recipients': company_totals(query, TOP_RECIPIENTS),
        'units': [] if unit else list(unit_totals(area_query)),
        'natures': list(nature_totals(query)),
        'top': largest(query, TOP_PAYMENTS),
    }


def expense_slices(natures):
    """Barra em partes dos maiores tipos de despesa; o restante vira uma parte só."""
    if len(natures) < 2 or any(row['share'] is None for row in natures):
        return None
    parts = [
        {'name': row['title'], 'share': row['share'], 'total': row['total']}
        for row in natures[:SHOWN_SLICES]
    ]
    rest = natures[SHOWN_SLICES:]
    if rest:
        parts.append({
            'name': plural(len(rest), 'outro tipo de despesa', 'outros tipos de despesa'),
            'share': sum(row['share'] for row in rest), 'total': sum(row['total'] or 0 for row in rest),
        })
    return {
        'label': 'Divisão por tipo de despesa: ' + ', '.join(f'{part["name"]} {brl(part["share"])}' for part in parts),
        'parts': [
            {'width': str(part['share']), 'name': part['name'],
             'detail': f'{brl(part["share"])} de cada R$ 100 · {brl_compact(part["total"])}'}
            for part in parts
        ],
    }


def plain_rows(rows):
    """As listas de "Detalhar" são longas e servem para escolher: só nome, código e valor."""
    return [
        {'title': row['title'], 'subtitle': ' · '.join(row['details']), 'value': row['value'], 'url': row['url']}
        for row in rows
    ]


def split_view(data, params, area, unit, has_areas):
    """A divisão do recorte (o próximo passo da trilha) e as outras listas de "Detalhar"."""
    total, units = data['total'], data['units']
    state = not unit and area in ('', EVERYTHING)
    noun = ' do órgão' if unit else ' dos demais' if area == OTHER else ' da área' if area in AREAS else ''
    scope = {**params, 'area': '' if area == EVERYTHING else area, 'orgao': unit}
    natures = nature_rows(data['natures'], total, scope, noun)
    by_unit = unit_rows(units, total, scope, noun)
    single_unit = ''
    if state and has_areas:
        chosen = {'kind': 'area', 'title': 'Por área', 'aside': 'agrupamento do portal',
                  'rows': area_rows(units, total, params)}
    elif not unit and len(units) > 1:
        chosen = {'kind': 'unit', 'title': 'Por órgão', 'rows': by_unit}
    else:
        chosen = {'kind': 'nature', 'title': 'Por tipo de despesa', 'rows': natures}
        single_unit = units[0]['name'] if units else ''
    return {
        'slices': expense_slices(natures) if chosen['kind'] != 'nature' else None,
        'breakdown': {**chosen, 'shown': chosen['rows'][:SHOWN_ROWS], 'rest': chosen['rows'][SHOWN_ROWS:]},
        'single_unit': single_unit,
        'unit_list': plain_rows(by_unit) if chosen['kind'] != 'unit' and len(units) > 1 else [],
        'nature_list': plain_rows(natures) if chosen['kind'] != 'nature' else [],
    }


def figures(data, label):
    items = [{'label': label, 'value': data['total'], 'kind': 'money'}]
    if data['of_state'] is not None:
        items.append({'label': 'Do total pago pelo estado', 'value': f'{brl(data["of_state"])} de cada R$ 100'})
    items += [
        {'label': 'Média por dia', 'value': data['per_day'], 'kind': 'compact'},
        {'label': 'Pagamentos registrados', 'value': data['count'], 'kind': 'count'},
    ]
    if data['payroll_share'] is not None:
        items.append({'label': 'Folha, de cada R$ 100', 'value': data['payroll_share'], 'kind': 'brl'})
    if data['internal'] is not None:
        items.append({'label': 'Pago a órgãos do próprio estado', 'value': data['internal'], 'kind': 'compact'})
    return items


def total_label(area, unit):
    if unit:
        return 'Total pago por este órgão'
    if area == OTHER:
        return 'Total pago pelos demais órgãos'
    return f'Total pago em {AREAS[area][0]}' if area in AREAS else 'Total pago no período'


def trail_steps(params, steps):
    """A trilha do recorte. Cada etapa mantém o ano e o mês; a última é a página atual."""
    trail = [{'label': EVERY_TITLE, 'url': choices_url(params) + '#resumo'}]
    trail += [{'label': label, 'url': url} for label, url in steps if label]
    trail[-1]['current'] = True
    return trail


def nature_name(query, nature):
    if nature == UNCLASSIFIED:
        return label_nature('', '')
    name = query.filter(nature_code=nature).aggregate(name=Max('nature_name'))['name']
    return label_nature(nature, name or '')


def other_year_url(year, query):
    """Ao trocar de ano no formulário, o recorte recomeça: órgãos e áreas mudam de um ano para outro."""
    month, area = query.get('mes', ''), query.get('area', '')
    published = len(PaymentMonth.published(year))
    return reverse('pagamentos:index') + choices_url({
        'ano': year,
        'mes': int(month) if short_filter(month) and 1 <= int(month) <= published else None,
        'area': area if year == AREA_YEAR and area in (*AREAS, OTHER) else None,
    })


def index(request):
    years = PaymentMonth.published_years()
    year = year_filter(request.GET['ano']) if 'ano' in request.GET else next(iter(years), None)
    context = {
        'years': years, 'year': year, 'glossary': terms(*GLOSSARY),
        'no_snapshot_message': PUBLIC_ERRORS['DADOS-001']['message'],
    }
    if 'ano' in request.GET and year is None:
        return invalid_filter(request, context)
    # "de" é o ano que estava na tela quando o formulário foi enviado.
    if year and request.GET.get('de', str(year)) != str(year):
        return redirect(other_year_url(year, request.GET))

    periods = PaymentMonth.published(year) if year else []
    if not periods:
        return render(request, 'pagamentos/index.html', context)

    area, unit, nature, creditor, raw_month, order, view = (
        request.GET.get(key, '') for key in ('area', 'orgao', 'despesa', 'credor', 'mes', 'ordem', 'ver')
    )
    has_areas = year == AREA_YEAR
    if (
        (area and area != EVERYTHING and (not has_areas or area not in (*AREAS, OTHER)))
        or (unit and not short_filter(unit))
        or (nature and nature != UNCLASSIFIED and not short_filter(nature))
        or (raw_month and (not short_filter(raw_month) or not 1 <= int(raw_month) <= len(periods)))
        or len(creditor) > 255 or '\x00' in creditor  # O PostgreSQL recusa o byte nulo.
        or order not in ('', RECENT)
        or view not in ('', RECORDS)
    ):
        return invalid_filter(request, context)

    month = int(raw_month) if raw_month else None
    params = {'ano': year, 'mes': month}
    shown = [periods[month - 1]] if month else periods
    period_query = Payment.objects.filter(month__in=shown)

    version = data_version(periods)
    # A lista de órgãos vem do período coletado. A soma da lista respeita o mês escolhido.
    all_units = cache.get_or_set(
        f'pagamentos:{year}:{version}:orgaos', lambda: unit_names(periods), CACHE_SECONDS,
    )
    if unit and (
        unit not in all_units
        or (area == OTHER and unit in ALL_UNITS)
        or (area in AREAS and unit not in AREAS[area][1])
    ):
        return invalid_filter(request, context)

    last_month = month or len(periods)
    collected = timezone.localtime(periods[last_month - 1].fetched_at, LOCAL_TIME_ZONE)
    # Data em que todos os meses exibidos já haviam sido conferidos com a fonte.
    verified_at = local_datetime(min(row.verified_at or row.fetched_at for row in shown))
    updated_at = local_datetime(min(row.fetched_at for row in shown))
    partial_note = periods[last_month - 1].partial_note
    last_day = collected.date() if partial_note else date(year, last_month, monthrange(year, last_month)[1])
    period = {'month': month, 'last_month': last_month, 'days': (last_day - date(year, month or 1, 1)).days + 1}
    period_text = month_range(year, month or 1, last_month) + partial_note

    # Despesa, recebedor, página ou ordem pedem a lista; sem eles, a página é o resumo do recorte.
    listing = view == RECORDS or bool(nature or creditor) or 'pagina' in request.GET or 'ordem' in request.GET
    scope_params = {**params, 'area': area, 'orgao': unit}
    filters = {**scope_params, 'despesa': nature, 'credor': creditor, 'ver': RECORDS if listing else '', 'ordem': order}
    chosen_area = area if area != EVERYTHING else ''
    trail_area = chosen_area or (area_of(unit) if unit and has_areas else '')
    unit_name = all_units.get(unit, '')
    scope_title = unit_name or area_title(trail_area) or EVERY_TITLE
    home_url = choices_url(params) + '#resumo'
    context.update({
        'has_data': True,
        'period': period_text,
        'updated_at': updated_at,
        'partial_month': bool(partial_note),
        'warning': f'{PUBLIC_ERRORS["DADOS-003"]["message"]} {updated_at}.'
        if PaymentMonth.objects.filter(year=year, failed_at__isnull=False).exists() else '',
        'empty_message': PUBLIC_ERRORS['DADOS-002']['message'],
        'months': [(number, name) for number, name in enumerate(MONTHS[:len(periods)], 1)],
        'month': month, 'area': area, 'unit': unit, 'nature': nature, 'creditor': creditor, 'order': order,
        'home_url': home_url,
        'all_months_url': choices_url(scope_params, mes=None),
        'chips': [
            {'label': str(year)},
            {'label': MONTHS[month - 1] if month else 'Todos os meses',
             'url': choices_url(filters, mes=None) if month else ''},
        ],
        'keep': [(key, value) for key, value in (
            ('de', year), ('area', area), ('orgao', unit), ('despesa', nature), ('credor', creditor),
            ('ver', RECORDS if listing else ''), ('ordem', order),
        ) if value],
        'scope_title': scope_title,
        'read': READ,
        'how': {
            'source_name': current_module('pagamentos').official,
            'updated_at': updated_at, 'verified_at': verified_at,
        },
    })
    steps = [
        (area_title(trail_area), choices_url(params, area=trail_area) + '#resumo'),
        (unit_name, choices_url(scope_params, area=trail_area) + '#resumo'),
    ]

    if listing:
        visible = apply_area(period_query, area)
        if unit:
            visible = visible.filter(unit_code=unit)
        label = nature_name(period_query, nature) if nature else ''
        if nature:
            visible = visible.filter(nature_code='' if nature == UNCLASSIFIED else nature)
        if creditor:
            visible = visible.filter(creditor_kind='company', creditor_name=creditor)
        steps += [
            (label, choices_url(scope_params, despesa=nature) + '#registros'),
            (creditor, choices_url(filters) + '#registros'),
            ('' if nature or creditor else 'Registros', ''),
        ]
        context['trail'] = trail_steps(params, steps)
        context.update(records(request, visible, filters))
        context['nature_label'] = label
        return render(request, 'pagamentos/index.html', context)

    context['trail'] = trail_steps(params, steps)
    data = cache.get_or_set(
        f'pagamentos:v{CACHE_FORMAT}:{year}:{version}:{month}:{area}:{unit}',
        lambda: scope_summary(period_query, area, unit, period), CACHE_SECONDS,
    )
    context['insight'] = data
    if not data:
        context.update(total=None, record_count=0)
        return render(request, 'pagamentos/index.html', context)

    view_data = split_view(data, params, area, unit, has_areas)
    context.update(view_data)
    context.update({
        'total': data['total'],
        'record_count': data['count'],
        'records_url': choices_url(scope_params, ver=RECORDS) + '#registros',
        'records_label': 'Ver o registro' if data['count'] == 1 else f'Ver os {count(data["count"])} registros',
        'figures': figures(data, total_label(area, unit)),
        'month_rows': month_rows(data['months'], bool(partial_note)),
        'recipients': recipient_rows(data['recipients'], {**scope_params, 'area': area or EVERYTHING}),
        'area_units': sorted(all_units.get(code, name) for code, name in AREAS[chosen_area][1].items())
        if chosen_area in AREAS and not unit else [],
        'area_groups': [
            (title, sorted(all_units.get(code, name) for code, name in units.items()))
            for title, units in AREAS.values()
        ] if view_data['breakdown']['kind'] == 'area' else [],
    })
    if not (chosen_area or unit):
        context['comparison'] = comparison_link()
    sections = [
        ('Resumo', 'resumo'),
        (view_data['breakdown']['title'], 'divisao'),
        ('Mês a mês', 'meses') if data['months'] else None,
        ('Quem mais recebeu', 'recebedores') if data['recipients'] else None,
        ('Maiores pagamentos', 'maiores'),
        ('Detalhar', 'detalhar'),
        ('Como ler', 'como-ler'),
    ]
    context['nav'] = [item for item in sections if item]
    return render(request, 'pagamentos/index.html', context)


def records(request, visible, filters):
    """A lista paginada dos registros do recorte, com o total deles."""
    totals = visible.aggregate(total=Sum('amount'), count=Count('pk'))
    order = filters['ordem']
    paginator = Paginator(visible.order_by(*(('-paid_on', '-id') if order == RECENT else ('-amount', '-id'))), PAGE_SIZE)
    paginator.count = totals['count']  # Já contado junto com o total.
    page = nearest_page(paginator, request.GET.get('pagina'))
    plain = {**filters, 'ordem': ''}
    result = {
        'listing': True,
        'insight': None,
        'total': totals['total'],
        'record_count': totals['count'],
        'page': page,
        'by_value_url': choices_url(plain) + '#registros',
        'by_date_url': choices_url(plain, ordem=RECENT) + '#registros',
        'previous_url': choices_url(filters, pagina=page.previous_page_number()) + '#registros'
        if page.has_previous() else '',
        'next_url': choices_url(filters, pagina=page.next_page_number()) + '#registros' if page.has_next() else '',
    }
    if totals['count']:
        result['figures'] = [
            {'label': 'Total registrado neste recorte', 'value': totals['total'], 'kind': 'money'},
            {'label': 'Registros', 'value': totals['count'], 'kind': 'count'},
        ]
        result['nav'] = [('Resumo', 'resumo'), ('Registros', 'registros'), ('Como ler', 'como-ler')]
    return result


def comparison_link():
    year, closed = PaymentMonth.comparable_years()
    if not year:
        return None
    reference = max(item for item in closed if item < year)
    return {'label': f'Comparar {year} com {reference}', 'url': f'{reverse("pagamentos:compare")}?ano={reference}'}


def invalid_filter(request, context):
    context['filter_error'] = PUBLIC_ERRORS['PAGAMENTOS-FILTRO']['message']
    return render(request, 'pagamentos/index.html', context, status=400)
