import re
from decimal import Decimal
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db.models import Count, Max, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.template.defaultfilters import floatformat
from django.urls import reverse

from portal.errors import PUBLIC_ERRORS
from portal.formatting import br_date, brl, brl_compact, count, local_datetime, quantity, role_label
from portal.glossary import terms
from portal.modules import current_module
from portal.pagination import nearest_page

from .destinations import ABROAD, BRAZIL, RORAIMA, UNKNOWN, fold
from .map_data import MUNICIPALITIES, VIEW_BOX
from .mappers import THEME_LABELS
from .models import DailySnapshot, DailyTrip

REGIONS = {'roraima': RORAIMA, 'brasil': BRAZIL, 'exterior': ABROAD}
REGION_LABELS = {'roraima': 'Em Roraima', 'brasil': 'Outros estados', 'exterior': 'Exterior'}
REGION_LIMITS = {RORAIMA: 15, BRAZIL: 14, ABROAD: 12}
TOP_AGENCIES = 6
TOP_PEOPLE = 5
RANKING_SIZE = 50
PAGE_SIZE = 20
PERSON_ID = r'[0-9a-f]{32}'  # HMAC gerado em mappers.py
READ = 'Valor alto reflete destino, cargo e tempo fora. Sozinho, não indica irregularidade.'
VIEWS = {'motivos': 'Motivos', 'orgaos': 'Órgãos', 'pessoas': 'Pessoas', 'valores': 'Valores e bilhetes'}
DEFAULT_VIEW = 'motivos'
PEOPLE_ORDERS = {
    'valor': ('Maior valor pago', ('-total', 'name', 'person_id')),
    'viagens': ('Mais viagens', ('-trip_count', '-total', 'person_id')),
}
TRIP_ORDERS = {
    'recentes': ('Mais recentes', ('-start', '-paid', 'id')),
    'valor': ('Maior valor pago', ('-paid', '-start', 'id')),
}
GLOSSARY = ('diaria', 'exercicio', 'empenho', 'pagamento', 'estorno')


def percent(part, whole):
    return Decimal(part) / Decimal(whole) * 100 if whole else Decimal('0')


def bar(value):
    # Texto, não número: o locale pt-BR trocaria o ponto por vírgula e invalidaria o CSS.
    return f'{value:.1f}'


def message(code):
    return PUBLIC_ERRORS[code]['message']


def page_url(anchor, **params):
    return '?' + urlencode({key: value for key, value in params.items() if value}) + f'#{anchor}'


def select_year(request):
    years = list(DailySnapshot.objects.values_list('year', flat=True))
    year = years[0] if years else None
    if 'ano' in request.GET:
        try:
            year = int(request.GET['ano'])
        except ValueError:
            return years, None, None, message('DIARIAS-ANO')
        if not 2000 <= year <= 9999:
            return years, None, None, message('DIARIAS-ANO')
    snapshot = DailySnapshot.objects.filter(year=year).exclude(summary={}).first() if year else None
    return years, year, snapshot, ''


def present(trip, *, include_name=False):
    """Prepara uma viagem para o bilhete; o nome aparece só quando solicitado."""
    get = trip.get if isinstance(trip, dict) else lambda key: getattr(trip, key)
    start, end = br_date(get('start')), br_date(get('end'))
    if start and end:
        period = start if start == end else f'{start} a {end}'
    else:
        period = 'Datas não informadas'
    status = get('status')
    role = get('role')
    result = {
        'destination': get('destination'), 'acronym': get('acronym'), 'period': period,
        'role': role_label(role.capitalize() if role.isupper() else role),
        'quantity': get('quantity'), 'daily_value': get('daily_value'), 'formula_ok': get('formula_ok'),
        'paid': get('paid'), 'reversed': get('reversed'), 'process': get('process'), 'sei_url': get('sei_url'),
        'reason': get('reason'), 'theme': THEME_LABELS[get('theme')],
        'status_label': DailyTrip.Status(status).label, 'unpaid': status != DailyTrip.Status.PAID,
    }
    if include_name:
        result['name'] = get('name')
    return result


def add_error(context, code):
    """Um parâmetro inválido não esconde o aviso de outro."""
    context['error'] = ' '.join(filter(None, [context['error'], message(code)]))


def map_scale(places):
    """Faixas proporcionais ao maior município, para um destino muito acima dos outros se destacar."""
    peak = max((place['count'] for place in places), default=0)
    limits = [int(peak * share) // 50 * 50 for share in (.3, .4, .6)]
    if not limits[0]:
        return [], lambda value: 1
    labels = [
        f'até {count(limits[0] - 1)}',
        f'{count(limits[0])} a {count(limits[1] - 1)}',
        f'{count(limits[1])} a {count(limits[2] - 1)}',
        f'{count(limits[2])} ou mais',
    ]
    legend = [{'level': level, 'label': label} for level, label in enumerate(labels, 1)]
    return legend, lambda value: 1 + sum(value >= limit for limit in limits)


def place_query(year, region, slug, view='', query=''):
    params = {'ano': year, 'regiao': region, 'lugar': slug, 'ver': view, 'busca': query}
    return urlencode({key: value for key, value in params.items() if value})


def place_rows(places, measure, year, selected, region_of, view='', query=''):
    peak = max((Decimal(place[measure]) for place in places), default=Decimal('0'))
    return [{
        **place,
        'url': f'?{place_query(year, region_of(place), place["slug"], view, query)}#lugares',
        'bar': bar(percent(place[measure], peak)),
        'selected': bool(selected) and place['slug'] == selected['slug'],
        'region_label': REGION_LABELS[region_of(place)],
    } for place in places]


def map_shapes(places, year, selected, level_of, view=''):
    by_slug = {place['slug']: place for place in places}
    shapes = []
    for slug, name, x, y, _width, path in MUNICIPALITIES:
        place = by_slug.get(slug)
        shapes.append({
            'slug': slug, 'name': name, 'x': x, 'y': y, 'path': path,
            'level': level_of(place['count']) if place else 0, 'count': place['count'] if place else 0,
            'url': f'?{place_query(year, "roraima", slug, view)}#lugares',
            'selected': bool(selected) and slug == selected['slug'],
        })
    # O selecionado vem por último para o contorno não ficar sob os vizinhos.
    return sorted(shapes, key=lambda shape: shape['selected'])


def scope_rows(summary):
    return [{**row, 'paid_bar': bar(Decimal(str(row['paid_share'])))} for row in summary['scopes']]


def scope_split(rows):
    """Quanto do dinheiro ficou em cada região, incluindo o destino não identificado."""
    return {
        'label': 'Valor pago: ' + ', '.join(f'{row["label"]} {floatformat(row["paid_share"], 0)}%' for row in rows),
        'parts': [
            {'width': row['paid_bar'], 'name': row['label'],
             'detail': f'{floatformat(row["paid_share"], 0)}% do valor · {count(row["count"])} viagens, '
                       f'{brl_compact(row["paid"])}'}
            for row in rows
        ],
    }


def theme_rows(summary, year):
    peak = max((Decimal(row['paid']) for row in summary['themes']), default=Decimal('0'))
    return [{
        'title': row['label'], 'subtitle': f'{count(row["count"])} viagens', 'value': brl_compact(row['paid']),
        'note': f'{floatformat(row["share"], 0)}% do valor', 'width': bar(percent(row['paid'], peak)),
        'tone': 'muted' if row['slug'] == 'outros' else '',
        'url': f'{reverse("diarias:trips")}?{urlencode({"ano": year, "tema": row["slug"]})}',
    } for row in summary['themes']]


def agency_rows(summary, year):
    agencies = summary['agencies']
    shown = agencies[:TOP_AGENCIES] + [row for row in agencies[TOP_AGENCIES:] if row['lump_sum']]
    peak = Decimal(agencies[0]['paid']) if agencies else Decimal('0')
    return [{
        'title': row['acronym'], 'subtitle': row['name'], 'value': brl_compact(row['paid']),
        'note': 'sem detalhe por viagem' if row['lump_sum'] and not row['count']
        else f'{count(row["count"])} viagens · {count(row["people"])} pessoas',
        'width': bar(percent(row['paid'], peak)), 'tone': 'muted' if not row['count'] else '',
        'url': f'{reverse("diarias:trips")}?{urlencode({"ano": year, "orgao": row["acronym"]})}' if row['count'] else '',
    } for row in shown]


def person_rows(rows, year):
    return [{
        'position': position, 'title': person['name'],
        'subtitle': ' · '.join(text for text in (person['agency'], role_label(person['role'])) if text),
        'value': brl(person['total']),
        'note': f'{count(person["trip_count"])} {"viagem" if person["trip_count"] == 1 else "viagens"}',
        'url': reverse('diarias:detail', args=[year, person['person_id']]),
    } for position, person in enumerate(rows, 1)]


def ranking(year, *, agency='', order='valor'):
    trips = DailyTrip.objects.filter(year=year)
    if agency:
        trips = trips.filter(acronym=agency)
    return trips.values('person_id').annotate(
        name=Max('name'), agency=Max('acronym'), role=Max('role'), trip_count=Count('id'),
        total=Sum('paid'), diarias=Sum('quantity', filter=Q(paid__gt=0)),
    ).order_by(*PEOPLE_ORDERS[order][1])


def page_context(snapshot, year, years):
    updated_at = local_datetime(snapshot.updated_at) if snapshot else ''
    context = {
        'snapshot': snapshot, 'year': year, 'years': sorted(set(years) | ({year} if year else set()), reverse=True),
        'period_label': f'Exercício {year}' if year else '',
        'period': f'Exercício {year}' if year else '',
        'updated_at': updated_at,
        'glossary': terms(*GLOSSARY),
        'no_data_message': f'{message("DADOS-001")} Isso não significa que não houve pagamentos.',
    }
    if snapshot:
        context['how'] = {'source_name': current_module('diarias').official, 'updated_at': updated_at}
    return context


def tab_content(view, summary, year):
    """Só a aba aberta é montada: as outras ficam a um link de distância."""
    if view == 'motivos':
        return {'rows': theme_rows(summary, year)}
    if view == 'orgaos':
        return {'rows': agency_rows(summary, year)}
    if view == 'pessoas':
        return {
            'roles': [{'title': role_label(row['label']), 'value': count(row['count'])} for row in summary['roles']],
            'rows': person_rows(ranking(year)[:TOP_PEOPLE], year),
            'description': (
                f'Metade das pessoas recebeu até {brl(summary["people"]["median"])} no ano. Os 10% que mais '
                f'receberam concentram {floatformat(summary["people"]["top_decile_share"], 0)}% do valor detalhado.'
            ),
        }
    by_scope = {row['scope']: row for row in summary['scopes']}
    return {
        'value_scopes': [by_scope[scope] for scope in (RORAIMA, BRAZIL, ABROAD)],
        'featured': [present(trip, include_name=True) for trip in summary['featured']],
    }


def index(request):
    years, year, snapshot, error = select_year(request)
    context = {**page_context(snapshot, year, years), 'error': error}
    if not snapshot:
        return render(request, 'diarias/index.html', context)

    summary = snapshot.summary
    view = request.GET.get('ver', DEFAULT_VIEW)
    if view not in VIEWS:
        add_error(context, 'DIARIAS-VER')
        view = DEFAULT_VIEW
    kept_view = '' if view == DEFAULT_VIEW else view
    places = summary['places']
    catalog = {place['slug']: (region, place) for region, scope in REGIONS.items() for place in places[scope]}
    asked_region = request.GET.get('regiao', '')
    asked_region = asked_region if asked_region in REGIONS else ''
    region = asked_region or 'roraima'
    slug = request.GET.get('lugar', '')
    selected, asked_slug = None, ''
    if slug in catalog:
        region, selected = catalog[slug]
        asked_slug = slug
    elif slug:
        add_error(context, 'DIARIAS-LUGAR')
    scope = REGIONS[region]
    region_places = places[scope][:REGION_LIMITS[scope]]
    selected = selected or next(iter(region_places), None)

    query = request.GET.get('busca', '').strip()[:80]
    region_of = lambda place: catalog[place['slug']][0]
    if query:
        needle = fold(query)
        found = [place for _, place in catalog.values() if needle in fold(place['name'])]
        rows = place_rows(found, 'paid', year, selected, region_of, kept_view, query)
    else:
        rows = place_rows(region_places, 'count' if scope == RORAIMA else 'paid', year, selected, region_of, kept_view)
    legend, level_of = map_scale(places[RORAIMA])

    scopes = scope_rows(summary)
    by_scope = {row['scope']: row for row in scopes}
    leaving = by_scope[BRAZIL]['count'] + by_scope[ABROAD]['count']
    leaving_paid = by_scope[BRAZIL]['paid_share'] + by_scope[ABROAD]['paid_share']
    out_of_ten = floatformat(leaving / summary['trips'] * 100 if summary['trips'] else 0, 0)
    context.update({
        'summary': summary,
        'figures': [
            {'label': 'Total pago em diárias', 'term': 'diaria', 'value': Decimal(summary['paid']), 'kind': 'money'},
            {'label': 'Viagens registradas', 'value': summary['trips'], 'kind': 'count'},
            {'label': 'Pessoas', 'value': summary['people']['count'], 'kind': 'count'},
            {'label': 'Diárias pagas', 'value': summary['daily_count'], 'kind': 'count'},
            {'label': 'Órgãos', 'value': len(summary['agencies']), 'kind': 'count'},
        ],
        'lump_warnings': [
            f'O total inclui {brl_compact(lump["paid"])} de {lump["agency"]} sem detalhe por viagem.'
            for lump in summary['lump_sums']
        ],
        'region': region,
        'regions': [
            {'label': REGION_LABELS[key], 'share': f'{floatformat(by_scope[REGIONS[key]]["count_share"], -1)}%',
             'url': page_url('lugares', ano=year, regiao=key, ver=kept_view), 'active': key == region and not query}
            for key in REGIONS
        ],
        'unknown_share': f'{floatformat(by_scope[UNKNOWN]["count_share"], -1)}%' if by_scope[UNKNOWN]['count'] else '',
        'show_map': scope == RORAIMA and not query, 'view_box': ' '.join(map(str, VIEW_BOX)),
        'shapes': map_shapes(places[RORAIMA], year, selected, level_of, kept_view), 'legend': legend,
        'place_rows': rows, 'query': query, 'count_measure': scope == RORAIMA and not query,
        'selected': selected, 'selected_region': REGION_LABELS[catalog[selected['slug']][0]] if selected else '',
        'selected_example': present(selected['example'], include_name=True) if selected and selected.get('example') else None,
        'selected_url': f'{reverse("diarias:trips")}?{urlencode({"ano": year, "lugar": selected["slug"]})}' if selected else '',
        'view': view, 'kept_view': kept_view,
        'tabs': [
            {'label': label, 'active': key == view,
             'url': page_url('abas', ano=year, regiao=asked_region, lugar=asked_slug, busca=query, ver=key)}
            for key, label in VIEWS.items()
        ],
        'tab': tab_content(view, summary, year),
        'split': scope_split(scopes),
        'split_title': f'{out_of_ten} de cada 100 viagens saem de Roraima e levam {floatformat(leaving_paid, 0)}% do dinheiro',
        'read': READ,
        'nav': [('Resumo', 'resumo'), ('Mapa', 'lugares'), ('Motivos, órgãos e pessoas', 'abas'), ('Como ler', 'como-ler')],
    })
    return render(request, 'diarias/index.html', context)


def trips(request):
    years, year, snapshot, error = select_year(request)
    context = {**page_context(snapshot, year, years), 'error': error, 'title': 'Viagens'}
    if not snapshot:
        return render(request, 'diarias/trips.html', context)
    summary = snapshot.summary
    names = {place['slug']: place['name'] for scope in summary['places'].values() for place in scope}
    agencies = [row for row in summary['agencies'] if row['count']]
    place = request.GET.get('lugar', '').strip()
    region = request.GET.get('regiao', '').strip()
    theme = request.GET.get('tema', '').strip()
    agency = request.GET.get('orgao', '').strip()
    order = request.GET.get('ordem', 'recentes')
    invalid = (
        (place and place not in names) or (region and region not in REGIONS) or (theme and theme not in THEME_LABELS)
        or (agency and agency not in {row['acronym'] for row in agencies}) or order not in TRIP_ORDERS
    )
    if invalid:
        context['error'] = message('DIARIAS-FILTRO')
        place, region, theme, agency, order = '', '', '', '', 'recentes'
    rows = DailyTrip.objects.filter(year=year)
    title = 'Todas as viagens'
    if place:
        rows = rows.filter(places__contains=[place])
        title = f'Viagens para {names[place]}'
    if region:
        rows = rows.filter(scope=REGIONS[region])
        title = f'Viagens: {REGION_LABELS[region].lower()}'
    if theme:
        rows = rows.filter(theme=theme)
    if agency:
        rows = rows.filter(acronym=agency)
    totals = rows.aggregate(total=Sum('paid'), people=Count('person_id', distinct=True), trips=Count('id'))
    page = nearest_page(Paginator(rows.order_by(*TRIP_ORDERS[order][1]), PAGE_SIZE), request.GET.get('pagina'))
    kept = {'ano': year, 'lugar': place, 'regiao': region, 'tema': theme, 'orgao': agency, 'ordem': order}
    query = urlencode({key: value for key, value in kept.items() if value})
    base = {key: value for key, value in (('ano', year), ('lugar', place), ('regiao', region)) if value}
    context.update({
        'title': title, 'place': place, 'region': region, 'theme': theme, 'agency': agency, 'order': order,
        'themes': THEME_LABELS.items(), 'agency_options': sorted(agencies, key=lambda row: row['acronym']),
        'orders': [(key, label) for key, (label, _) in TRIP_ORDERS.items()],
        'totals': totals, 'page': page, 'tickets': [present(trip, include_name=True) for trip in page.object_list],
        'previous_url': f'?{query}&pagina={page.previous_page_number()}' if page.has_previous() else '',
        'next_url': f'?{query}&pagina={page.next_page_number()}' if page.has_next() else '',
        'filtered': bool(theme or agency or order != 'recentes'),
        'clear_url': '?' + urlencode(base) if theme or agency or order != 'recentes' else '',
        'read': READ,
    })
    return render(request, 'diarias/trips.html', context)


def people(request):
    years, year, snapshot, error = select_year(request)
    context = {**page_context(snapshot, year, years), 'error': error}
    if not snapshot:
        return render(request, 'diarias/people.html', context)
    agencies = [row for row in snapshot.summary['agencies'] if row['count']]
    agency = request.GET.get('orgao', '').strip()
    order = request.GET.get('ordem', 'valor')
    if (agency and agency not in {row['acronym'] for row in agencies}) or order not in PEOPLE_ORDERS:
        context['error'] = message('DIARIAS-FILTRO')
        agency, order = '', 'valor'
    rows = ranking(year, agency=agency, order=order)
    context.update({
        'rows': person_rows(rows[:RANKING_SIZE], year), 'total_count': rows.count(), 'agency': agency, 'order': order,
        'agency_options': sorted(agencies, key=lambda row: row['acronym']),
        'orders': [(key, label) for key, (label, _) in PEOPLE_ORDERS.items()],
        'filtered': bool(agency or order != 'valor'),
        'clear_url': '?' + urlencode({'ano': year}) if agency or order != 'valor' else '',
        'read': READ,
    })
    return render(request, 'diarias/people.html', context)


def detail(request, year, person_id):
    if not re.fullmatch(PERSON_ID, person_id):
        raise Http404('Pessoa não encontrada neste exercício.')
    snapshot = get_object_or_404(DailySnapshot, year=year)
    rows = list(DailyTrip.objects.filter(year=year, person_id=person_id).order_by('-start', '-paid', 'id'))
    if not rows:
        raise Http404('Pessoa não encontrada neste exercício.')
    daily_count = sum((row.quantity or Decimal('0') for row in rows if row.paid > 0), Decimal('0'))
    response = render(request, 'diarias/detail.html', {
        **page_context(snapshot, year, [year]), 'person': rows[0], 'tickets': [present(trip) for trip in rows],
        'figures': [
            {'label': 'Total pago', 'value': sum((row.paid for row in rows), Decimal('0')), 'kind': 'brl'},
            {'label': 'Viagens', 'value': len(rows), 'kind': 'count'},
            {'label': 'Diárias pagas', 'value': quantity(daily_count)},
        ],
        'back_url': reverse('diarias:people') + '?' + urlencode({'ano': year}),
        'read': READ,
    })
    # Ficha individual: a consulta é pública, mas buscadores não precisam indexar pessoas por nome.
    response['X-Robots-Tag'] = 'noindex'
    return response
