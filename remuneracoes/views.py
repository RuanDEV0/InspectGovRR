from decimal import Decimal
from urllib.parse import urlencode

from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.urls import reverse

from portal.errors import PUBLIC_ERRORS
from portal.formatting import MONTHS, brl, brl_compact, local_datetime, mask_cpf, role_label
from portal.glossary import terms
from portal.modules import current_module

from .mappers import MINIMUM_WAGES, present_row
from .models import PayrollSnapshot
from .services import recent_periods

# Campos do detalhamento com rótulos em linguagem simples (termo oficial entre parênteses).
STATEMENT_LABELS = (
    ('base', 'Salário-base (vencimento)'),
    ('other', 'Adicionais e gratificações'),
    ('mandatory', 'Descontos obrigatórios: impostos e previdência'),
    ('authorized', 'Descontos autorizados, como empréstimos'),
    ('gross', 'Total antes dos descontos (bruto)'),
    ('net', 'Valor recebido (líquido)'),
)
EVENT_KINDS = {'P': 'Acréscimo', 'D': 'Desconto'}
READ = 'A equivalência em salários mínimos é uma conta, não um julgamento.'
NO_WAGE_READ = 'Não há salário mínimo de referência cadastrado para este ano; mostramos só os valores.'
AGENCY_LIMIT = 200


def snapshot_context(snapshot):
    wage = MINIMUM_WAGES.get(snapshot.year) if snapshot else None
    period = month_name(snapshot.year, snapshot.month) if snapshot else ''
    updated_at = local_datetime(snapshot.updated_at) if snapshot else ''
    context = {
        'snapshot': snapshot,
        'period': period,
        'period_label': period,
        'updated_at': updated_at,
        'wage': {**wage, 'formatted': brl(wage['amount'])} if wage else None,
        'glossary': terms('bruto', 'liquido', 'matricula'),
    }
    if snapshot:
        context['how'] = {'source_name': current_module('remuneracoes').official, 'updated_at': updated_at}
    return context


def month_name(year, month):
    return f'{MONTHS[month - 1]} de {year}'


def read_line(wage):
    return READ if wage else NO_WAGE_READ


def month_pager(periods, year, month, filters=None):
    """As setas levam ao mês publicado mais próximo; os meses pulados são ditos pelo nome."""
    current = year * 12 + month - 1
    published = sorted(item_year * 12 + item_month - 1 for item_year, item_month in periods)
    previous = max((item for item in published if item < current), default=None)
    following = min((item for item in published if item > current), default=None)

    def parts(item):
        item_year, item_month = divmod(item, 12)
        return item_year, item_month + 1

    def address(item):
        if item is None:
            return ''
        item_year, item_month = parts(item)
        return reverse('remuneracoes:index') + '?' + urlencode({'ano': item_year, 'mes': item_month, **(filters or {})})

    def gap(first, last):
        if first > last:
            return ''
        if first == last:
            return f'{month_name(*parts(first))} não está disponível.'
        return f'De {month_name(*parts(first))} a {month_name(*parts(last))} não há meses disponíveis.'

    missing = [
        gap(previous + 1, current - 1) if previous is not None else '',
        gap(current + 1, following - 1) if following is not None else '',
    ]
    return {
        'label': month_name(year, month), 'previous_url': address(previous), 'next_url': address(following),
        'previous_label': month_name(*parts(previous)) if previous is not None else '',
        'next_label': month_name(*parts(following)) if following is not None else '',
        'missing': ' '.join(text for text in missing if text),
    }


def person_row(row, query_string, year, month):
    details = [row['agency']]
    if row['equivalent']:
        details.append(f'≈ {row["equivalent"]} salários mínimos')
    if row['membership_count'] > 1:
        details.append(f'{row["membership_count"]} vínculos de trabalho')
    return {
        'position': row['position'], 'title': row['name'], 'subtitle': ' · '.join(details),
        'value': brl_compact(row['amount']),
        'url': reverse('remuneracoes:detail', args=[year, month, row['id']]) + f'?{query_string}',
    }


def index(request):
    periods = list(PayrollSnapshot.objects.values_list('year', 'month'))
    default_year, default_month = periods[0] if periods else next(recent_periods())
    error = ''
    try:
        year = int(request.GET.get('ano', default_year))
        month = int(request.GET.get('mes', default_month))
        if not 2000 <= year <= 9999 or not 1 <= month <= 12:
            raise ValueError
    except (ValueError, TypeError):
        year, month = default_year, default_month
        error = PUBLIC_ERRORS['ENTRADA-001']['message']
    snapshot = PayrollSnapshot.objects.filter(year=year, month=month).first() if not error else None
    agency = request.GET.get('orgao', '').strip()
    # O órgão vai para o chip e para os links: tamanho, byte nulo e CPF digitado são recusados.
    if len(agency) > AGENCY_LIMIT or '\x00' in agency or mask_cpf(agency) != agency:
        agency, error = '', PUBLIC_ERRORS['ENTRADA-001']['message']
        snapshot = None
    multiple = request.GET.get('multiplas') == '1'
    rows = snapshot.rows if snapshot else []
    # O órgão escolhido continua no formulário mesmo em um mês em que não aparece.
    agencies = sorted({row['agency'] for row in rows} | ({agency} if agency else set()))
    filtered = [present_row(row, year) for row in rows
                if (not agency or row['agency'] == agency)
                and (not multiple or row['membership_count'] > 1)]
    query_string = urlencode({
        'ano': year, 'mes': month, 'orgao': agency, **({'multiplas': '1'} if multiple else {}),
    })
    reset_url = reverse('remuneracoes:index') + '?' + urlencode({'ano': year, 'mes': month})
    chips = []
    if agency:
        kept = {'ano': year, 'mes': month, **({'multiplas': '1'} if multiple else {})}
        chips.append({'label': agency, 'url': reverse('remuneracoes:index') + '?' + urlencode(kept)})
    if multiple:
        kept = {'ano': year, 'mes': month, **({'orgao': agency} if agency else {})}
        chips.append({'label': 'Mais de um vínculo', 'url': reverse('remuneracoes:index') + '?' + urlencode(kept)})
    context = snapshot_context(snapshot)
    context.update({
        'rows': [person_row(row, query_string, year, month) for row in filtered],
        'total_count': len(rows), 'agencies': agencies,
        'years': sorted({p[0] for p in periods} | {year}, reverse=True),
        'months': list(enumerate(MONTHS, 1)), 'year': year, 'month': month,
        'agency': agency, 'multiple': multiple, 'chips': chips, 'clear_url': reset_url if chips else '',
        'filter_error': f'{error} Referência: ENTRADA-001' if error else '',
        'pager': month_pager(periods, year, month, {
            **({'orgao': agency} if agency else {}), **({'multiplas': '1'} if multiple else {}),
        }) if periods and not error else None,
        # O hero mostra o mês pedido, mesmo quando ele não tem dados.
        'period': '' if error else month_name(year, month),
        'status': 'Último período disponível' if snapshot and (year, month) == periods[0] else '',
        'result_count_label': f'{len(filtered)} de {len(rows)} registros',
        'reset_url': reset_url,
        'empty_period_description': f'{PUBLIC_ERRORS["DADOS-001"]["message"]} Isso não significa que não houve pagamentos.',
        'read': read_line(context['wage']) if snapshot else '',
        'nav': [('Lista do mês', 'lista'), ('Como ler', 'como-ler')] if snapshot else None,
    })
    return render(request, 'remuneracoes/index.html', context)


def detail(request, year, month, record_id):
    snapshot = get_object_or_404(PayrollSnapshot, year=year, month=month)
    row = next((row for row in snapshot.rows if row['id'] == str(record_id)), None)
    if row is None:
        raise Http404('Registro não encontrado neste período.')
    statements = [{
        **statement,
        'role': role_label(statement['role']),
        'amounts': [(label, brl(statement[key])) for key, label in STATEMENT_LABELS],
        'events': [{**event, 'formatted': brl(event['amount']),
                    'kind_label': EVENT_KINDS.get(event['kind'], event['kind'] or 'Tipo não informado')}
                   for event in statement['events']],
    } for statement in row['statements']]
    gross_values = [statement['gross'] for statement in row['statements']]
    comparable = bool(gross_values) and all(value is not None for value in gross_values)
    mismatch = comparable and sum((Decimal(value) for value in gross_values), Decimal('0')) != Decimal(row['amount'])
    back_params = {'ano': year, 'mes': month}
    if request.GET.get('orgao'):
        back_params['orgao'] = request.GET['orgao']
    if request.GET.get('multiplas') == '1':
        back_params['multiplas'] = '1'
    context = snapshot_context(snapshot)
    person = present_row(row, year)
    person['memberships'] = [
        {**membership, 'role': role_label(membership['role'])} for membership in person['memberships']
    ]
    response = render(request, 'remuneracoes/detail.html', {
        **context, 'row': person,
        'statements': statements, 'mismatch': mismatch,
        'back_url': reverse('remuneracoes:index') + '?' + urlencode(back_params),
        'read': read_line(context['wage']),
    })
    # Ficha individual: a consulta é pública, mas buscadores não precisam indexar pessoas por nome.
    response['X-Robots-Tag'] = 'noindex'
    return response
