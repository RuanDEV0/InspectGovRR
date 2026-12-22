"""Consultas, rótulos e cálculos de Pagamentos, usados pela página, pela comparação e pela API.

Todo número derivado é um cálculo do portal sobre os registros importados.
"""

import hashlib
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Count, Max, Q, Sum

from .areas import AREAS, NATURE_LABELS
from .models import Payment

ALL_UNITS = tuple(code for _, codes in AREAS.values() for code in codes)
OTHER = 'outros'
EVERYTHING = 'todos'
UNCLASSIFIED = 'sem-classificacao'
CACHE_SECONDS = 3600
CENT = Decimal('0.01')
# Valor de descTipoDespesa que a fonte usa nos registros de folha.
PAYROLL = 'Folha de Pagamento'
# Modalidade 91 (3º e 4º dígitos da natureza): operação entre órgãos do próprio orçamento.
INTERNAL = Q(nature_code__regex=r'^[0-9]{2}91')


def year_filter(value):
    if len(value) != 4 or not value.isascii() or not value.isdecimal():
        return None
    year = int(value)
    return year if 2000 <= year <= 9999 else None


def per_hundred(value, total):
    """Quanto de cada R$ 100 do total corresponde ao valor. Só vale para somas positivas."""
    if value is None or not total or total <= 0 or value < 0:
        return None
    return (value / total * 100).quantize(CENT, rounding=ROUND_HALF_UP)


def bar_width(value, peak):
    """Largura de uma barra, em porcentagem do maior valor. É desenho, não é dinheiro."""
    return f'{max(value, 0) / peak * 100:.1f}' if peak > 0 else '0'


def label_nature(code, name):
    return NATURE_LABELS.get(code, name or (f'Natureza {code}' if code else 'Tipo de despesa não informado'))


def data_version(periods):
    """Muda quando qualquer mês exibido é recoletado, invalidando os resumos guardados."""
    stamp = ','.join(f'{row.pk}:{row.fetched_at.timestamp()}' for row in periods)
    return hashlib.sha256(stamp.encode()).hexdigest()[:16]


def apply_area(query, area):
    if area == OTHER:
        return query.exclude(unit_code__in=ALL_UNITS)
    if area in AREAS:
        return query.filter(unit_code__in=AREAS[area][1])
    return query


def unit_names(periods):
    return dict(Payment.objects.filter(month__in=periods).values('unit_code')
                .annotate(name=Max('unit_name')).values_list('unit_code', 'name'))


def summary(query):
    """Total, quantidade, folha e pagamentos a órgãos do próprio Estado."""
    return query.aggregate(
        total=Sum('amount'), count=Count('pk'),
        payroll=Sum('amount', filter=Q(expense_type=PAYROLL)), internal=Sum('amount', filter=INTERNAL),
    )


def unit_totals(query):
    return query.values('unit_code').annotate(name=Max('unit_name'), total=Sum('amount')) \
        .order_by('-total', 'unit_code')


def nature_totals(query):
    return query.values('nature_code').annotate(name=Max('nature_name'), total=Sum('amount')) \
        .order_by('-total', 'nature_code')


def monthly_totals(query):
    return dict(query.values_list('paid_on__month').annotate(total=Sum('amount')))


def company_totals(query, limit):
    """Empresas e órgãos que mais receberam, sem a folha de pagamento."""
    return list(
        query.filter(creditor_kind='company').exclude(expense_type=PAYROLL).exclude(creditor_name='')
        .values('creditor_name').annotate(total=Sum('amount'), count=Count('pk'))
        .order_by('-total', 'creditor_name')[:limit]
    )


def largest(query, limit):
    return list(query.order_by('-amount', '-id')[:limit])
