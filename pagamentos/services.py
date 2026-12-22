"""Coleta e publica os pagamentos mês a mês.

Cada mês é substituído dentro de uma transação: qualquer divergência desfaz tudo
e mantém a versão anterior no ar.
"""

from contextlib import contextmanager, nullcontext
from datetime import datetime
from decimal import Decimal

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from integrations.fiplan_api.client import FiplanClient
from portal.formatting import LOCAL_TIME_ZONE

from .mappers import normalize
from .models import Payment, PaymentMonth

BATCH_SIZE = 1000
# Depois de tantos meses seguidos com falha, a fonte provavelmente está fora do ar.
MAX_CONSECUTIVE_FAILURES = 3


class PaymentSyncError(ValueError):
    pass


@contextmanager
def year_lock(year):
    if connection.vendor != 'postgresql':
        yield
        return

    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_try_advisory_lock(%s, %s)', [165479, year])
        acquired = cursor.fetchone()[0]
    if not acquired:
        raise PaymentSyncError('Já há uma coleta de pagamentos para este ano.')
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_unlock(%s, %s)', [165479, year])


def api_context(client):
    if client is not None:
        return nullcontext(client)
    try:
        return FiplanClient()
    except ValueError as exc:
        raise PaymentSyncError(str(exc)) from exc


def filters_for_month(year, month):
    return {'anoInicio': year, 'anoFinal': year, 'mesInicio': month, 'mesFinal': month}


def page_count(payload):
    if not isinstance(payload, dict):
        raise ValueError('Listagem de pagamentos inválida.')
    count = payload.get('totalElements')
    rows = payload.get('content')
    if (type(count) is not int or count < 0 or payload.get('number') != 0
            or not isinstance(rows, list) or len(rows) != min(1, count)):
        raise ValueError('Contagem inválida na listagem de pagamentos.')
    return count


def source_count(api, year, month):
    return page_count(api.get_payments_page(filters_for_month(year, month)))


def collect_month(api, year, month, *, accept_empty=False):
    expected = source_count(api, year, month)
    with transaction.atomic():
        period, _ = PaymentMonth.objects.get_or_create(year=year, month=month)
        had_records = period.fetched_at is not None and period.record_count > 0
        period.payments.all().delete()

        # Grava em lotes enquanto lê, sem manter o mês inteiro na memória.
        batch, seen = [], set()
        count, total = 0, Decimal('0.00')
        for item in api.iter_payments_export(filters_for_month(year, month)):
            data = normalize(item, year, month)
            key = (data['unit_code'], data['number'])
            if key in seen:
                raise ValueError('Documento repetido na exportação mensal.')
            seen.add(key)
            count += 1
            total += data['amount']
            batch.append(Payment(month=period, **data))
            if len(batch) == BATCH_SIZE:
                Payment.objects.bulk_create(batch)
                batch = []
        if count != expected:
            raise ValueError('A exportação diverge da quantidade esperada.')
        if count == 0 and had_records and not accept_empty:
            # Uma resposta vazia não apaga um mês que já tinha registros; só `sync_payments --accept-empty` aceita.
            raise ValueError('A fonte devolveu 0 registros para um mês que já tinha dados.')
        Payment.objects.bulk_create(batch)

        period.record_count, period.total = count, total
        period.fetched_at = period.verified_at = timezone.now()
        period.failed_at, period.failure_type = None, ''
        period.save()
    return period


def mark_failed(year, month, exc):
    PaymentMonth.objects.update_or_create(year=year, month=month, defaults={
        'failed_at': timezone.now(), 'failure_type': type(exc).__name__,
    })


def collect_months(api, year, months, *, accept_empty=False):
    """Coleta cada mês de forma independente e relata as falhas ao final."""
    collected, failures, in_row = [], [], 0
    for month in months:
        try:
            collected.append(collect_month(api, year, month, accept_empty=accept_empty))
            in_row = 0
        except Exception as exc:
            mark_failed(year, month, exc)
            failures.append(f'mês {month:02d} ({type(exc).__name__})')
            in_row += 1
            if in_row >= MAX_CONSECUTIVE_FAILURES:
                break
    if failures:
        raise PaymentSyncError(f'Coleta interrompida em {", ".join(failures)}.')
    return collected


def local_today():
    return datetime.now(LOCAL_TIME_ZONE).date()


def latest_month(year, today):
    return today.month if year == today.year else 12


def sync_payments(*, year=None, month_end=None, months=None, client=None, today=None, accept_empty=False):
    """Recoleta os meses pedidos; sem indicação, o ano inteiro até o mês atual."""
    today = today or local_today()
    year = year if year is not None else today.year
    if not 2000 <= year <= today.year:
        raise PaymentSyncError('Escolha um ano entre 2000 e o ano atual.')
    latest = latest_month(year, today)
    if months is None:
        months = range(1, (month_end if month_end is not None else latest) + 1)
    months = sorted(set(months))
    if not months or not 1 <= months[0] <= months[-1] <= latest:
        raise PaymentSyncError('Escolha um mês dentro do período disponível.')

    with year_lock(year), api_context(client) as api:
        return collect_months(api, year, months, accept_empty=accept_empty)


def hot_months(today):
    """O mês atual e os anteriores que a fonte ainda costuma alterar."""
    index = today.year * 12 + today.month - 1
    return {((index - back) // 12, (index - back) % 12 + 1) for back in range(settings.PAYMENTS_HOT_MONTHS)}


def refresh_payments(*, client=None, today=None):
    """Coleta diária: os meses quentes primeiro e depois os que faltam em anos já carregados.

    Uma falha não impede os demais anos nem os meses mais antigos; ela é relatada ao final.
    """
    today = today or local_today()
    published = set(PaymentMonth.objects.filter(fetched_at__isnull=False).values_list('year', 'month'))
    # Um ano anterior só é atualizado se já estiver no portal.
    loaded = {year for year, _ in published} | {today.year}
    hot = {item for item in hot_months(today) if item[0] in loaded}
    missing = {(year, month) for year in loaded for month in range(1, latest_month(year, today) + 1)}
    groups = [hot, missing - published - hot]

    collected, errors = [], []
    with api_context(client) as api:
        for wanted in groups:
            for year in sorted({year for year, _ in wanted}, reverse=True):
                months = [month for item_year, month in wanted if item_year == year]
                try:
                    collected += sync_payments(year=year, months=months, client=api, today=today)
                except PaymentSyncError as exc:
                    errors.append(str(exc))
    if errors:
        raise PaymentSyncError(' '.join(errors))
    return collected


def attempted_at(row):
    """Última tentativa de coleta do mês. Uma falha conta, para não travar o rodízio nele."""
    return max(row.fetched_at, row.failed_at or row.fetched_at)


def verify_payments(*, client=None, today=None):
    """Confere os meses fechados pela contagem e recoleta um deles por vez, em rodízio.

    A contagem acha registros incluídos ou removidos; o rodízio, valores alterados.
    Um mês com falha não impede a conferência dos demais.
    """
    today = today or local_today()
    hot = hot_months(today)
    closed = sorted((row for row in PaymentMonth.objects.filter(fetched_at__isnull=False)
                     if (row.year, row.month) not in hot), key=lambda row: (attempted_at(row), row.id))
    counts = {'checked': 0, 'recollected': [], 'totals_changed': []}
    if not closed:
        return counts

    errors, in_row = [], 0
    with api_context(client) as api:
        stale, unchanged = [], []
        for row in closed:
            try:
                differs = source_count(api, row.year, row.month) != row.record_count
            except Exception as exc:
                errors.append(f'contagem de {row.year}-{row.month:02d} ({type(exc).__name__})')
                in_row += 1
                if in_row >= MAX_CONSECUTIVE_FAILURES:
                    break
                continue
            in_row = 0
            (stale if differs else unchanged).append(row)
        counts['checked'] = len(stale) + len(unchanged)
        PaymentMonth.objects.filter(pk__in=[row.pk for row in unchanged]).update(verified_at=timezone.now())
        for row in stale + unchanged[:1]:
            try:
                period, = sync_payments(year=row.year, months=[row.month], client=api, today=today)
            except PaymentSyncError as exc:
                errors.append(str(exc))
                continue
            counts['recollected'].append(f'{row.year}-{row.month:02d}')
            if (period.record_count, period.total) != (row.record_count, row.total):
                counts['totals_changed'].append(f'{row.year}-{row.month:02d}')
    if errors:
        raise PaymentSyncError(' '.join(errors))
    return counts


def describe_payments(periods):
    if not periods:
        return 'Pagamentos: nenhum mês a atualizar.'
    return (
        f'Pagamentos atualizados: {sum(row.record_count for row in periods)} registros em '
        f'{len(periods)} mês(es) ({", ".join(str(row) for row in periods)}).'
    )
