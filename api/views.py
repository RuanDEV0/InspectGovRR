"""API de leitura. Só lê o banco; nunca consulta a API Transparência RR.

Todo número derivado é um cálculo do portal e vem marcado em ``origem``. O status
mostra a situação operacional das coletas e exige um token.
"""

import hmac
from datetime import datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from django.http import Http404, JsonResponse
from django.utils import timezone
from django.utils.cache import patch_cache_control
from django.views.decorators.http import require_safe

from integrations.jobs import JOBS
from integrations.models import JobRun, JobSetting
from pagamentos.comparison import ComparisonError, resolve_comparison, year_summary
from pagamentos.models import PaymentMonth
from pagamentos.selectors import CACHE_SECONDS, PAYROLL, data_version, label_nature, per_hundred, year_filter
from portal.errors import PUBLIC_ERRORS

# Aumente quando mudar o formato do resumo guardado em cache.
CACHE_FORMAT = 1
ORIGIN = 'calculado_pelo_portal'
SOURCE = {
    'nome': 'API Transparência RR',
    'descricao': 'API de consultas do Portal da Transparência do Governo de Roraima.',
    'endpoint': '/api/v1/pagamento/json',
}
MIN_TOKEN_LENGTH = 24
LATE_AFTER_INTERVALS = 2
# Sem sinal do agendador por tanto tempo, ele provavelmente parou (worker fora do ar, cron desativado).
SIGNAL_MAX_AGE = timedelta(days=2)
TOP_NATURES = 10

ORIGEM_TEXT = {
    'valor': ORIGIN,
    'descricao': 'Os números são somas e proporções calculadas pelo InspectGovRR sobre os registros da API; '
                 'não são campos devolvidos pela API.',
}
FORMULAS = {
    'total': 'soma de valorPagamento dos registros do período',
    'folha': 'soma dos registros com descTipoDespesa igual a "' + PAYROLL + '"',
    'de_cada_100': 'valor dividido pelo total do período, vezes 100',
    'pago_a_orgaos_do_estado': 'soma dos registros cuja natureza de despesa tem modalidade de aplicação 91',
}


def money(value):
    return None if value is None else format(Decimal(value), 'f')


def stamp(value):
    return value.isoformat() if isinstance(value, datetime) else None


def reply(payload, *, status=200, public=False):
    response = JsonResponse(payload, status=status, json_dumps_params={'ensure_ascii': False})
    if public and status == 200:
        patch_cache_control(response, public=True, max_age=CACHE_SECONDS)
    else:
        patch_cache_control(response, no_store=True)
    return response


def error(code, message, status):
    return reply({'erro': code, 'mensagem': message}, status=status)


def authorized(request):
    token = settings.STATUS_API_TOKEN
    if len(token) < MIN_TOKEN_LENGTH:
        raise Http404
    header = request.headers.get('Authorization', '')
    scheme, _, given = header.partition(' ')
    return scheme.lower() == 'bearer' and hmac.compare_digest(given.strip().encode(), token.encode())


def job_state(job, setting, now):
    runs = JobRun.objects.filter(job=job.name)
    last, last_success = runs.first(), runs.filter(status=JobRun.Status.SUCCESS).first()
    # O web não tem as flags do agendador: vale o que o agendador gravou.
    enabled = bool(setting and setting.enabled)
    interval = timedelta(seconds=setting.interval_seconds) if setting and setting.interval_seconds else None
    late = bool(enabled and interval and (
        last_success is None or now - last_success.started_at > interval * LATE_AFTER_INTERVALS
    ))
    return {
        'nome': job.name,
        'habilitada': enabled,
        'situacao': last.status if last else 'nunca_executada',
        'iniciada_em': stamp(last.started_at) if last else None,
        'finalizada_em': stamp(last.finished_at) if last else None,
        'ultimo_sucesso_em': stamp(last_success.started_at) if last_success else None,
        'tipo_de_erro': last.error_type if last else '',
        'atrasada': late,
        'com_problema': bool(enabled and ((last and last.status == JobRun.Status.FAILED) or late)),
    }


@require_safe
def status(request):
    if not authorized(request):
        response = error('STATUS-401', 'Informe o token de acesso.', 401)
        response['WWW-Authenticate'] = 'Bearer'
        return response
    now = timezone.now()
    settings_by_job = {row.job: row for row in JobSetting.objects.all()}
    last_signal = max((row.seen_at for row in settings_by_job.values()), default=None)
    silent = last_signal is None or now - last_signal > SIGNAL_MAX_AGE
    jobs = [job_state(job, settings_by_job.get(job.name), now) for job in JOBS.values()]
    failed_months = list(PaymentMonth.objects.filter(failed_at__isnull=False).order_by('year', 'month'))
    return reply({
        'gerado_em': stamp(now),
        'ok': not silent and not any(item['com_problema'] for item in jobs) and not failed_months,
        'agendador': {'ultimo_sinal_em': stamp(last_signal), 'sem_sinal': silent},
        'coletas': jobs,
        'pagamentos': {
            'anos_publicados': PaymentMonth.published_years(),
            'meses_com_falha': [
                {'ano': row.year, 'mes': row.month, 'falha_em': stamp(row.failed_at), 'tipo_de_erro': row.failure_type}
                for row in failed_months
            ],
        },
    })


def summarize_year(periods):
    data = year_summary(periods)
    total = data['total']
    natures = sorted(data['natures'].items(), key=lambda item: (-item[1]['total'], item[0]))
    return {
        'total': money(total),
        'pagamentos_registrados': data['count'],
        'folha': {'valor': money(data['payroll']), 'de_cada_100': money(per_hundred(data['payroll'], total))},
        'pago_a_orgaos_do_estado': money(data['internal']),
        'por_mes': [
            {'mes': row.month, 'valor': money(row.total), 'registros': row.record_count} for row in periods
        ],
        'por_tipo_de_despesa': [
            {'codigo_natureza': code, 'nome': label_nature(code, row['name']), 'valor': money(row['total']),
             'de_cada_100': money(per_hundred(row['total'], total))}
            for code, row in natures[:TOP_NATURES]
        ],
    }


@require_safe
def payments_summary(request):
    years = PaymentMonth.published_years()
    year = year_filter(request.GET['ano']) if 'ano' in request.GET else next(iter(years), None)
    if year is None and 'ano' in request.GET:
        return error('PAGAMENTOS-FILTRO', PUBLIC_ERRORS['PAGAMENTOS-FILTRO']['message'], 400)
    periods = PaymentMonth.published(year) if year else []
    if not periods:
        return error('DADOS-001', PUBLIC_ERRORS['DADOS-001']['message'], 404)

    body = cache.get_or_set(
        f'api:resumo:v{CACHE_FORMAT}:{year}:{data_version(periods)}', lambda: summarize_year(periods), CACHE_SECONDS,
    )
    last = periods[-1]
    return reply({
        'fonte': SOURCE,
        'origem': ORIGEM_TEXT,
        'periodo': {'ano': year, 'mes_inicial': 1, 'mes_final': last.month},
        'mes_final_em_andamento': not last.is_closed,
        'coletado_em': stamp(min(row.fetched_at for row in periods)),
        'conferido_em': stamp(min(row.verified_at or row.fetched_at for row in periods)),
        'atualizacao_pendente': PaymentMonth.objects.filter(year=year, failed_at__isnull=False).exists(),
        'formulas': FORMULAS,
        **body,
    }, public=True)


def changes(item):
    """Diferença e variação com sinal (atual − referência); ``sentido`` repete o sinal em palavras."""
    negative = item['direction'] == 'a menos'
    sign = -1 if negative else 1
    return {
        'atual': money(item['current']), 'referencia': money(item['previous']),
        'diferenca': None if item['difference'] is None else money(item['difference'] * sign),
        'sentido': item['direction'] or None,
        'variacao_percentual': None if item['percent_value'] is None else money(item['percent_value'] * sign),
    }


@require_safe
def payments_comparison(request):
    try:
        result = resolve_comparison(request.GET['ano'] if 'ano' in request.GET else None)
    except ComparisonError as exc:
        if exc.invalid:
            return error('COMPARACAO-FILTRO', exc.message, 400)
        return error('DADOS-004', PUBLIC_ERRORS['DADOS-004']['message'], 404)
    data = result['data']
    return reply({
        'fonte': SOURCE,
        'origem': ORIGEM_TEXT,
        'ano_atual': result['year'],
        'ano_de_referencia': result['reference'],
        'meses_comparados': {'primeiro': 1, 'ultimo': result['months']},
        'avisos': result['limits'],
        'coletado_em': stamp(result['collected_at']),
        'conferido_em': stamp(result['verified_at']),
        'atualizacao_pendente': result['failed_update'],
        'formulas': {
            **FORMULAS,
            'diferenca': 'atual − referência, com sinal; negativa quando o ano atual é menor',
            'variacao_percentual': '(atual − referência) / referência × 100, com sinal e uma casa; '
                                   'nula quando a referência é zero ou negativa',
            'correcao_pela_inflacao': 'não há',
        },
        'total': changes(data['total']),
        'pagamentos_registrados': data['count'],
        'folha': changes(data['payroll']),
        'pago_a_orgaos_do_estado': changes(data['internal']),
        'por_mes': [{'mes': index, **changes(item)} for index, item in enumerate(data['months'], 1)],
        'por_tipo_de_despesa': [
            {'codigo_natureza': row['code'], 'nome': row['label'], **changes(row)} for row in data['natures']
        ],
        'por_orgao_presente_nos_dois_anos': [
            {'codigo_unidade': row['code'], 'nome': row['label'], **changes(row)} for row in data['units']
        ],
        'orgaos_em_um_so_ano': {
            'somente_ano_atual': [{'nome': row['label'], 'valor': money(row['total'])}
                                  for row in data['units_only_current']],
            'somente_referencia': [{'nome': row['label'], 'valor': money(row['total'])}
                                   for row in data['units_only_previous']],
        },
    }, public=True)
