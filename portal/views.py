from django.db import connection
from django.http import HttpResponse
from django.shortcuts import render
from django.urls import reverse

from contratos.models import ContractSnapshot
from diarias.models import DailySnapshot
from pagamentos.models import PaymentMonth
from receita_arrecadada.models import RevenueSnapshot
from remuneracoes.mappers import present_row
from remuneracoes.models import PayrollSnapshot
from unidades.models import Unit

from .errors import PUBLIC_ERRORS
from .formatting import MONTHS, brl_compact, count, month_range
from .glossary import GLOSSARY_GROUPS, TERMS
from .modules import AVAILABLE, grouped


def _highlights():
    """O número de cada tema, com o período. Lê só o necessário de cada conjunto publicado."""
    items = {}
    revenue = RevenueSnapshot.objects.values('fiscal_year', 'month_start', 'month_end', 'rows__0').first()
    if revenue and revenue['rows__0']:
        top = revenue['rows__0']
        period = month_range(revenue['fiscal_year'], revenue['month_start'], revenue['month_end'])
        items['receita_arrecadada:index'] = {
            'label': f'Maior arrecadação · {period}', 'value': brl_compact(top['amount']), 'caption': top['unit_name'],
        }
    years = PaymentMonth.published_years()
    if years:
        periods = PaymentMonth.published(years[0])
        items['pagamentos:index'] = {
            'label': f'Pagamentos registrados · {month_range(years[0], 1, len(periods))}{periods[-1].partial_note}',
            'value': brl_compact(sum(row.total for row in periods)),
            'caption': f'soma de {count(sum(row.record_count for row in periods))} registros',
        }
    payroll = PayrollSnapshot.objects.values('year', 'month', 'rows__0').first()
    if payroll and payroll['rows__0']:
        top = present_row(payroll['rows__0'], payroll['year'])
        items['remuneracoes:index'] = {
            'label': f'Maior salário bruto · {MONTHS[payroll["month"] - 1]} de {payroll["year"]}',
            'value': brl_compact(top['amount']),
            'caption': f'≈ {top["equivalent"]} salários mínimos em um mês' if top['equivalent'] else top['agency'],
        }
    contracts = ContractSnapshot.objects.values('fiscal_year', 'summary').first()
    summary = contracts['summary'] if contracts else {}
    if {'contracted', 'contracts', 'suppliers'} <= summary.keys():
        items['contratos:index'] = {
            'label': f'Contratos com vigência em {contracts["fiscal_year"]}',
            'value': brl_compact(summary['contracted']),
            'caption': f'soma de {count(summary["contracts"])} contratos com {count(summary["suppliers"])} fornecedores',
        }
    # O mesmo exercício que o módulo abre: o mais recente.
    dailies = DailySnapshot.objects.values('year', 'summary__paid').first()
    if dailies and dailies['summary__paid'] is not None:
        items['diarias:index'] = {
            'label': f'Total pago em diárias · {dailies["year"]}',
            'value': brl_compact(dailies['summary__paid']), 'caption': 'soma do portal',
        }
    units = Unit.objects.count()
    if units:
        items['unidades:list'] = {
            'label': 'Órgãos e fundos cadastrados', 'value': count(units),
            'caption': 'com orçamento próprio no estado',
        }
    return items


def _door_row(module, highlight):
    """A linha de um tema em uma porta: a pergunta (ou o nome curto), o recorte e o número."""
    if not highlight:
        highlight = {'label': 'Ainda sem dados importados', 'value': '', 'caption': ''}
    return {
        'title': module.question, 'short_title': module.nav_label, 'url': reverse(module.url_name),
        'subtitle': ' · '.join(text for text in (highlight['label'], highlight['caption']) if text),
        'value': highlight['value'],
    }


def home(request):
    highlights = _highlights()
    groups = grouped()
    return render(request, 'pages/home/index.html', {
        'has_highlights': bool(highlights),
        'questions': [module for entry in groups for module in entry['available']],
        'groups': [
            {
                'group': entry['group'],
                'rows': [_door_row(module, highlights.get(module.url_name)) for module in entry['available']],
                'upcoming': ', '.join(module.nav_label for module in entry['upcoming']),
            }
            for entry in groups
        ],
    })


def glossary(request):
    themes = {module.url_name: module.nav_label for module in AVAILABLE}
    groups = [
        {
            'key': key, 'title': title,
            'terms': [
                {
                    'slug': item.slug, 'plain': item.plain, 'term': item.term, 'explanation': item.explanation,
                    'module_url': reverse(item.module) if item.module in themes else '',
                    'module_label': themes.get(item.module, ''),
                }
                for item in TERMS.values() if item.group == key
            ],
        }
        for key, title in GLOSSARY_GROUPS
    ]
    return render(request, 'pages/glossary/index.html', {
        'groups': groups,
        'detail': f'{len(TERMS)} termos, na ordem do caminho do dinheiro',
        'read': 'Cada termo aparece com a tradução para o dia a dia e o nome técnico.',
        'how': {'source_name': ''},
        'nav': [(group['title'], f'grupo-{group["key"]}') for group in groups],
    })


def healthz(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
    except Exception:
        return HttpResponse('unavailable', status=503, content_type='text/plain')
    return HttpResponse('ok', content_type='text/plain')


def page_not_found(request, exception):
    return render(request, 'pages/errors/error.html', {
        'error_code': 'NAVEGACAO-404',
        'error': PUBLIC_ERRORS['NAVEGACAO-404'],
        'action_url': reverse('home'),
        'action_label': 'Voltar ao início',
    }, status=404)


def server_error(request):
    return render(request, 'pages/errors/error.html', {
        'error_code': 'SISTEMA-500',
        'error': PUBLIC_ERRORS['SISTEMA-500'],
        'action_url': request.path,
        'action_label': 'Tentar novamente',
    }, status=500)
