"""Mede se os meses publicados na fonte mudam, quanto ela demora e se respeita os filtros.

Guarda somente contagens, somas e hashes: nenhum registro, nome ou documento.
"""

import hashlib
import json
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from statistics import quantiles

from django.conf import settings

from integrations.fiplan_api.client import FiplanClient
from portal.formatting import LOCAL_TIME_ZONE

from .mappers import normalize
from .services import filters_for_month, page_count


DEFAULT_FILE = 'var/sonda/pagamentos.jsonl'


@contextmanager
def series(path=None):
    """Abre a série para acréscimo e devolve a função que grava uma linha."""
    path = Path(settings.BASE_DIR) / (path or DEFAULT_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as output:
        def write(kind, result):
            record = {'at': datetime.now(LOCAL_TIME_ZONE).isoformat(timespec='seconds'), 'kind': kind, **result}
            line = json.dumps(record, ensure_ascii=False)
            output.write(line + '\n')
            output.flush()
            return line

        yield write


def probe_years(api, write, years=None, today=None):
    """Mede cada mês já iniciado do ano corrente e do anterior."""
    today = today or datetime.now(LOCAL_TIME_ZONE).date()
    failures = months = 0
    for year in years or [today.year, today.year - 1]:
        for month in range(1, (today.month if year == today.year else 12) + 1):
            result = probe_month(api, year, month)
            months += 1
            failures += 'error' in result
            yield write('month', result)
    if failures == months:
        raise ValueError('Nenhum mês foi medido.')


def run_probe():
    """Job diário: grava a medição e devolve quantas linhas foram registradas."""
    with FiplanClient() as api, series() as write:
        return {'months': sum(1 for _ in probe_years(api, write))}


def timed_count(api, filters):
    started = time.monotonic()
    count = page_count(api.get_payments_page(filters))
    return count, round((time.monotonic() - started) * 1000)


def export_rows(api, year, month, extra=None):
    items = api.iter_payments_export({**filters_for_month(year, month), **(extra or {})})
    return [normalize(item, year, month) for item in items]


def digest(rows):
    """Identifica o conteúdo exibido pelo portal, sem depender da ordem da exportação."""
    lines = sorted(json.dumps(data, sort_keys=True, default=str) for data in rows)
    return hashlib.sha256('\n'.join(lines).encode()).hexdigest()


def probe_month(api, year, month):
    result = {'year': year, 'month': month}
    try:
        result['count'], result['count_ms'] = timed_count(api, filters_for_month(year, month))
        started = time.monotonic()
        rows = export_rows(api, year, month)
        result['export_ms'] = round((time.monotonic() - started) * 1000)
        result['rows'] = len(rows)
        result['total'] = str(sum((data['amount'] for data in rows), Decimal('0.00')))
        result['digest'] = digest(rows)
    except Exception as exc:
        result['error'] = type(exc).__name__
    return result


def documents(rows):
    return Counter((data['unit_code'], data['number']) for data in rows)


def check_filter(api, year, month, label, extra, expected):
    result = {'filter': label, 'expected': len(expected)}
    try:
        count, result['count_ms'] = timed_count(api, {**filters_for_month(year, month), **extra})
        rows = export_rows(api, year, month, extra)
    except Exception as exc:
        result['error'] = type(exc).__name__
        return result
    got, wanted = documents(rows), documents(expected)
    result.update(
        count=count, rows=len(rows),
        missing=sum((wanted - got).values()), extra=sum((got - wanted).values()),
    )
    return result


def check_filters(api, year, month):
    """Compara cada filtro da fonte com o mesmo recorte feito sobre o mês inteiro."""
    rows = export_rows(api, year, month)
    if not rows:
        return []

    def most_common(field, pool):
        return Counter(data[field] for data in pool if data[field]).most_common(1)[0][0]

    unit = most_common('unit_code', rows)
    nature = most_common('nature_code', rows)
    cases = [
        ('codUnidadeOrcamentaria', {'codUnidadeOrcamentaria': unit}, lambda d: d['unit_code'] == unit),
        ('codNaturezaDespesa', {'codNaturezaDespesa': nature}, lambda d: d['nature_code'] == nature),
    ]
    companies = [data for data in rows if data['creditor_name']]
    if companies:
        name = most_common('creditor_name', companies)
        # O trecho sem o primeiro e o último caractere só retorna algo se a busca for parcial.
        fragment = name[1:-1]
        cases += [
            ('nomeCredor exato', {'nomeCredor': name}, lambda d: d['creditor_name'] == name),
            ('nomeCredor minúsculo', {'nomeCredor': name.lower()}, lambda d: d['creditor_name'] == name),
            ('nomeCredor parcial', {'nomeCredor': fragment},
             lambda d: fragment.casefold() in d['creditor_name'].casefold()),
        ]
    return [
        check_filter(api, year, month, label, extra, [data for data in rows if match(data)])
        for label, extra, match in cases
    ]


def percentile_summary(values):
    if len(values) < 2:
        return (values[0], values[0]) if values else (None, None)
    cuts = quantiles(values, n=20, method='inclusive')
    return round(cuts[9]), round(cuts[18])


def summarize(records):
    """Resume a série: meses que mudaram, falhas e latência da contagem."""
    months, latencies, days = {}, [], set()
    for record in records:
        if record.get('kind') != 'month':
            continue
        days.add(record['at'][:10])
        key = (record['year'], record['month'])
        item = months.setdefault(key, {'digest': None, 'changes': [], 'failures': 0, 'total': None, 'count': None})
        if 'count_ms' in record:
            latencies.append(record['count_ms'])
        if 'digest' not in record:
            item['failures'] += 1
            continue
        if item['digest'] and item['digest'] != record['digest']:
            item['changes'].append({
                'at': record['at'][:10],
                'count': record['rows'] - item['count'],
                'total': str(Decimal(record['total']) - Decimal(item['total'])),
            })
        item.update(digest=record['digest'], total=record['total'], count=record['rows'])
    return {'days': sorted(days), 'months': months, 'latency': percentile_summary(latencies)}
