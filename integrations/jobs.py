"""Registro das coletas e execução sem estado em memória.

O estado fica em ``JobRun``: qualquer gatilho (laço local, cron ou fluxo externo)
pode chamar ``run_due_jobs`` sem repetir o que já está em dia.
"""

import logging
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Callable

import environ
from django.conf import settings
from django.db import connection
from django.utils import timezone

from contratos.services import sync_contract_details, sync_contracts
from diarias.services import local_year, sync_dailies
from integrations.fiplan_api.client import FiplanClient
from integrations.models import JobRun, JobSetting
from pagamentos.probe import run_probe
from pagamentos.services import refresh_payments, verify_payments
from receita_arrecadada.services import sync_revenue
from remuneracoes.services import sync_payroll
from unidades.services import sync_units

logger = logging.getLogger(__name__)
LOCK_SPACE = 165480
DAY = timedelta(hours=24)
# Um agendamento diário pode chegar atrasado ou adiantado (o cron do GitHub chega a atrasar horas):
# o job fica vencido 1/8 do intervalo antes do fim, no máximo 3 horas.
SLACK = timedelta(hours=3)
SLACK_FRACTION = 8
# Depois de uma falha, tenta de novo sem esperar o intervalo inteiro nem insistir na fonte.
RETRY_AFTER = timedelta(hours=6)
# O sinal do agendador é regravado, no máximo, a cada hora; mudanças são gravadas na hora.
SIGNAL_REFRESH = timedelta(hours=1)


@dataclass(frozen=True)
class Job:
    name: str
    run: Callable[[], dict]
    interval: Callable[[], timedelta]
    enabled: Callable[[], bool]


def flag(name, default=False):
    return environ.Env().bool(name, default=default)


def has_credentials():
    env = environ.Env()
    return bool(env('FIPLAN_USERNAME', default='') and env('FIPLAN_PASSWORD', default=''))


def daily():
    return DAY


def general_interval():
    minutes = environ.Env().int('FIPLAN_SYNC_INTERVAL_MINUTES', default=1440)
    if minutes < 1:
        raise ValueError('FIPLAN_SYNC_INTERVAL_MINUTES deve ser maior que zero')
    return timedelta(minutes=minutes)


def collect_units():
    with FiplanClient() as api:
        return {'units': sync_units(api)}


def collect_revenue():
    return {'rows': len(sync_revenue().rows)}


def collect_payroll():
    return {'rows': len(sync_payroll().rows)}


def collect_contracts():
    snapshot = sync_contracts()
    return {'year': snapshot.fiscal_year, 'details': sync_contract_details(snapshot.fiscal_year)}


def collect_dailies():
    snapshot = sync_dailies(year=local_year())
    return {'year': snapshot.year, 'records': snapshot.source_count}


def collect_payments():
    periods = refresh_payments()
    return {'months': [f'{row.year}-{row.month:02d}' for row in periods],
            'records': sum(row.record_count for row in periods)}


def payments_enabled():
    return flag('FIPLAN_PAYMENTS_AUTO_SYNC_ENABLED')


JOBS = {job.name: job for job in (
    Job('unidades', collect_units, general_interval, lambda: flag('FIPLAN_AUTO_SYNC_ENABLED')),
    Job('receita', collect_revenue, daily,
        lambda: flag('FIPLAN_REVENUE_AUTO_SYNC_ENABLED', has_credentials())),
    Job('remuneracoes', collect_payroll, daily,
        lambda: flag('FIPLAN_PAYROLL_AUTO_SYNC_ENABLED', has_credentials())),
    Job('contratos', collect_contracts, daily,
        lambda: flag('FIPLAN_CONTRACTS_AUTO_SYNC_ENABLED', has_credentials())),
    Job('diarias', collect_dailies, daily, lambda: flag('FIPLAN_DAILIES_AUTO_SYNC_ENABLED')),
    Job('pagamentos', collect_payments, daily, payments_enabled),
    Job('pagamentos-verificacao', verify_payments, daily, payments_enabled),
    Job('fonte-sonda', run_probe, daily, lambda: flag('FIPLAN_SOURCE_PROBE_ENABLED')),
)}


@contextmanager
def job_lock(name):
    if connection.vendor != 'postgresql':
        yield True
        return
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_try_advisory_lock(%s, hashtext(%s))', [LOCK_SPACE, name])
        acquired = cursor.fetchone()[0]
    try:
        yield acquired
    finally:
        if acquired:
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_unlock(%s, hashtext(%s))', [LOCK_SPACE, name])


def is_due(job, now):
    last = JobRun.objects.filter(job=job.name).first()
    if last is None:
        return True
    interval = job.interval()
    if last.status == JobRun.Status.SUCCESS:
        wait = interval - min(interval / SLACK_FRACTION, SLACK)
    else:
        wait = min(interval, RETRY_AFTER)
    return now - last.started_at >= wait


def execute(job, *, only_if_due=False):
    """Devolve o ``JobRun``, ou ``None`` se outro processo está com o job ou ele está em dia."""
    with job_lock(job.name) as acquired:
        # A conferência vem depois do bloqueio para dois gatilhos não repetirem a coleta.
        if not acquired:
            logger.warning('Job %s não executou: outro processo está com o bloqueio.', job.name)
            return None
        if only_if_due and not is_due(job, timezone.now()):
            return None
        if connection.vendor == 'postgresql':
            # Com o bloqueio adquirido, uma execução ainda aberta foi interrompida.
            JobRun.objects.filter(job=job.name, status=JobRun.Status.RUNNING).update(
                status=JobRun.Status.FAILED, error_type='Interrompida', finished_at=timezone.now(),
            )
        run = JobRun.objects.create(job=job.name)
        try:
            run.counts = job.run()
            run.status = JobRun.Status.SUCCESS
        except Exception as exc:
            # Mensagens de erros HTTP podem conter URL e identificadores.
            run.status = JobRun.Status.FAILED
            run.error_type = type(exc).__name__
        run.finished_at = timezone.now()
        run.save(update_fields=('status', 'counts', 'error_type', 'finished_at'))
        return run


def record_settings(now):
    """Grava, por coleta, se está habilitada e o intervalo, para o status do web ler."""
    known = {row.job: row for row in JobSetting.objects.all()}
    for job in JOBS.values():
        try:
            enabled = bool(job.enabled())
        except ValueError:
            enabled = False
        try:
            interval = int(job.interval().total_seconds())
        except ValueError:
            interval = None
        row = known.get(job.name)
        if row and (row.enabled, row.interval_seconds) == (enabled, interval) and now - row.seen_at < SIGNAL_REFRESH:
            continue
        JobSetting.objects.update_or_create(job=job.name, defaults={
            'enabled': enabled, 'interval_seconds': interval, 'seen_at': now,
        })


def run_due_jobs(*, should_stop=lambda: False):
    """Executa, um por vez, os jobs habilitados e vencidos. Falha de um não impede os outros."""
    try:
        record_settings(timezone.now())
    except Exception as exc:
        # O sinal é monitoramento: se falhar, as coletas continuam e o status acusa a falta de sinal.
        logger.error('Não foi possível gravar o sinal do agendador (%s).', type(exc).__name__)
    for job in JOBS.values():
        if should_stop():
            return
        try:
            run = execute(job, only_if_due=True) if job.enabled() else None
        except ValueError as exc:
            # Configuração inválida de um job (por exemplo, o intervalo) não impede os demais.
            logger.error('Job %s ignorado por configuração inválida (%s); confira o intervalo.', job.name,
                         type(exc).__name__)
            continue
        if run:
            yield run


def describe(run):
    if run.status == JobRun.Status.SUCCESS:
        return f'Coleta {run.job} concluída: {run.counts}'
    return f'Coleta {run.job} falhou: {run.error_type}'


def reload_env():
    """Aplica alterações do .env sem reiniciar o processo."""
    environ.Env.read_env(settings.BASE_DIR / '.env', overwrite=True)
