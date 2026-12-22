"""Fluxos de importação e configuração que protegem a consistência do portal."""

import os
import re
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from integrations.fiplan_api.client import EXPORT_LIMITS, FiplanClient
from integrations.jobs import JOBS, Job, execute, reload_env, run_due_jobs
from integrations.models import CreditorSnapshot, JobRun, JobSetting, SyncRun
from integrations.sync.creditors import PAGE_SIZE, sync_creditors
from integrations.sync.runner import run_sync
from unidades.models import Unit


class FakeFiplanClient:
    def __init__(self):
        self.total_pago = '100.00'

    def get_units(self):
        return [{
            'codigoUnidadeOrcamentaria': '101',
            'descricaoUnidadeOrcamentaria': 'Unidade de teste',
            'sigla': 'UT',
        }]

    def get_creditor_stats(self, unit_code, fiscal_year, nature_code, page, page_size):
        return {'listaCredores': [{
            'identificacaoCredor': '12345678000190',
            'credor': 'Empresa de teste',
            'totalPago': self.total_pago,
            'totalLiquidado': '120.00',
            'quantidadePagamentos': 2,
        }]}


class SyncTests(TestCase):
    def test_repeated_sync_replaces_snapshot_without_doubling_total(self):
        client = FakeFiplanClient()
        run_sync(fiscal_year=2026, nature_code='33903900', client=client)
        client.total_pago = '150.00'
        run_sync(fiscal_year=2026, nature_code='33903900', client=client)

        self.assertEqual(Unit.objects.count(), 1)
        self.assertEqual(CreditorSnapshot.objects.count(), 2)
        latest = SyncRun.objects.first().creditor_snapshots.get()
        self.assertEqual(latest.total_pago, Decimal('150.00'))
        self.assertEqual(SyncRun.objects.filter(status=SyncRun.Status.SUCCESS).count(), 2)

    def test_invalid_second_page_preserves_previous_snapshot(self):
        client = FakeFiplanClient()
        run_sync(fiscal_year=2026, nature_code='33903900', client=client)

        def repeated_page(*args):
            item = client.get_creditor_stats_original(*args)['listaCredores'][0]
            return {'listaCredores': [
                {**item, 'identificacaoCredor': f'{index:014d}'}
                for index in range(PAGE_SIZE)
            ]}

        client.get_creditor_stats_original = client.get_creditor_stats
        client.get_creditor_stats = repeated_page
        with self.assertRaises(ValueError):
            sync_creditors(client, SyncRun.objects.first(), 2026, '33903900')
        self.assertEqual(CreditorSnapshot.objects.count(), 1)

    def test_failed_run_keeps_last_complete_snapshot(self):
        client = FakeFiplanClient()
        run_sync(fiscal_year=2026, nature_code='33903900', client=client)
        client.get_creditor_stats = lambda *args: {'erro': 'resposta incompleta'}

        with self.assertRaises(ValueError):
            run_sync(fiscal_year=2026, nature_code='33903900', client=client)

        kept = CreditorSnapshot.objects.get()
        self.assertEqual((kept.total_pago, kept.run.status), (Decimal('100.00'), SyncRun.Status.SUCCESS))
        self.assertEqual(SyncRun.objects.filter(status=SyncRun.Status.FAILED).count(), 1)
        self.assertEqual(SyncRun.objects.get(status=SyncRun.Status.FAILED).error_message, 'creditors: ValueError')

    def test_failed_run_does_not_persist_private_exception_text(self):
        client = FakeFiplanClient()
        client.get_units = lambda: (_ for _ in ()).throw(ValueError('cpf=12345678901'))

        with self.assertRaises(ValueError):
            run_sync(fiscal_year=2026, nature_code='33903900', client=client)

        run = SyncRun.objects.get()
        self.assertEqual(run.error_message, 'units: ValueError')
        self.assertNotIn('12345678901', run.error_message)

    def test_integration_urls_are_not_public(self):
        client = FakeFiplanClient()
        run_sync(fiscal_year=2026, nature_code='33903900', client=client)
        with patch('integrations.fiplan_api.client.FiplanClient', side_effect=AssertionError('API chamada')):
            self.assertEqual(self.client.get('/unidades/').status_code, 200)
            for path in (
                '/integrations/',
                '/integrations/get-units',
                '/integrations/get-list-credor',
                '/integrations/get-dailies',
                '/integrations/get-token',
            ):
                self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(CreditorSnapshot.objects.count(), 1)


class JobConfigTests(SimpleTestCase):
    def test_env_changes_toggle_jobs_and_interval_without_restart(self):
        with TemporaryDirectory() as folder:
            env_file = Path(folder) / '.env'
            env_file.write_text('FIPLAN_AUTO_SYNC_ENABLED=False\nFIPLAN_SYNC_INTERVAL_MINUTES=60\n')
            with override_settings(BASE_DIR=Path(folder)), patch.dict(os.environ, {}, clear=False):
                reload_env()
                self.assertFalse(JOBS['unidades'].enabled())
                self.assertEqual(JOBS['unidades'].interval(), timedelta(hours=1))
                env_file.write_text('FIPLAN_AUTO_SYNC_ENABLED=True\nFIPLAN_SYNC_INTERVAL_MINUTES=5\n')
                reload_env()
                self.assertTrue(JOBS['unidades'].enabled())
                self.assertEqual(JOBS['unidades'].interval(), timedelta(minutes=5))

    def test_revenue_job_depends_on_credentials_and_can_be_paused(self):
        with patch.dict(os.environ, {'FIPLAN_USERNAME': 'user', 'FIPLAN_PASSWORD': 'password'}, clear=True):
            self.assertTrue(JOBS['receita'].enabled())
            self.assertFalse(JOBS['pagamentos'].enabled())
            self.assertFalse(JOBS['fonte-sonda'].enabled())
            os.environ['FIPLAN_REVENUE_AUTO_SYNC_ENABLED'] = 'False'
            self.assertFalse(JOBS['receita'].enabled())


class JobRunnerTests(TestCase):
    def setUp(self):
        self.calls = []

        def job(name, error=None, enabled=True):
            def run():
                self.calls.append(name)
                if error:
                    raise error
                return {'rows': 1}
            return Job(name, run, lambda: timedelta(hours=24), lambda: enabled)

        jobs = (job('falha', ValueError('cpf=12345678901')), job('ok'), job('desligada', enabled=False))
        patcher = patch.dict(JOBS, {item.name: item for item in jobs}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def age(self, job, **delta):
        JobRun.objects.filter(job=job).update(started_at=timezone.now() - timedelta(**delta))

    def test_failure_is_isolated_and_keeps_only_the_error_type(self):
        self.assertEqual([run.job for run in run_due_jobs()], ['falha', 'ok'])
        failed = JobRun.objects.get(job='falha')
        self.assertEqual((failed.status, failed.error_type, failed.counts), ('failed', 'ValueError', {}))
        self.assertIsNotNone(failed.finished_at)
        self.assertEqual(JobRun.objects.get(job='ok').counts, {'rows': 1})

    def test_due_jobs_survive_restart_and_tolerate_an_early_daily_trigger(self):
        list(run_due_jobs())
        self.assertEqual(list(run_due_jobs()), [])
        self.age('ok', hours=23, minutes=50)
        self.age('falha', hours=5)
        self.assertEqual([run.job for run in run_due_jobs()], ['ok'])
        self.age('falha', hours=7)
        self.assertEqual([run.job for run in run_due_jobs()], ['falha'])

    def test_invalid_interval_of_one_job_does_not_stop_the_others(self):
        def bad_interval():
            raise ValueError('intervalo inválido')
        broken = Job('quebrada', lambda: {}, bad_interval, lambda: True)
        with patch.dict(JOBS, {'quebrada': broken}):
            JobRun.objects.create(job='quebrada', status=JobRun.Status.SUCCESS)
            with self.assertLogs('integrations.jobs', 'ERROR'):
                self.assertEqual([run.job for run in run_due_jobs()], ['falha', 'ok'])

    def test_scheduler_records_what_is_enabled_and_refreshes_only_when_needed(self):
        list(run_due_jobs())
        rows = {row.job: row for row in JobSetting.objects.all()}
        self.assertEqual({name: (row.enabled, row.interval_seconds) for name, row in rows.items()},
                         {'falha': (True, 86400), 'ok': (True, 86400), 'desligada': (False, 86400)})
        first_seen = rows['ok'].seen_at
        list(run_due_jobs())
        self.assertEqual(JobSetting.objects.get(job='ok').seen_at, first_seen)
        JobSetting.objects.filter(job='ok').update(seen_at=first_seen - timedelta(hours=2))
        list(run_due_jobs())
        self.assertGreater(JobSetting.objects.get(job='ok').seen_at, first_seen - timedelta(hours=1))

    def test_due_window_tolerates_a_late_cron_of_the_previous_day(self):
        list(run_due_jobs())
        self.age('ok', hours=21, minutes=30)
        self.age('falha', hours=1)
        self.assertEqual([run.job for run in run_due_jobs()], ['ok'])
        self.age('ok', hours=20)
        self.assertEqual(list(run_due_jobs()), [])

    def test_failure_to_record_the_signal_does_not_stop_the_collections(self):
        with patch('integrations.jobs.record_settings', side_effect=RuntimeError('host=segredo')):
            with self.assertLogs('integrations.jobs', 'ERROR') as logs:
                self.assertEqual([run.job for run in run_due_jobs()], ['falha', 'ok'])
        self.assertNotIn('segredo', ''.join(logs.output))

    def test_commands_print_only_the_error_class_when_the_database_fails(self):
        leak = OperationalError('password authentication failed for user "dono" host ep-1.neon.tech')
        for name, args, target in (
            ('run_due_jobs', (), 'integrations.jobs.is_due'),
            ('run_job', ('ok',), 'integrations.management.commands.run_job.execute'),
        ):
            with self.subTest(command=name), patch(target, side_effect=leak):
                with self.assertRaises(CommandError) as caught:
                    call_command(name, *args)
                message = str(caught.exception)
                self.assertIn('OperationalError', message)
                self.assertNotIn('dono', message)
                self.assertNotIn('neon', message)

    def test_command_reports_when_nothing_is_due(self):
        list(run_due_jobs())
        out = StringIO()
        call_command('run_due_jobs', stdout=out)
        self.assertIn('Nenhuma coleta vencida e habilitada.', out.getvalue())

    def test_manual_execution_ignores_the_interval_and_closes_abandoned_run(self):
        abandoned = JobRun.objects.create(job='desligada')
        run = execute(JOBS['desligada'])
        abandoned.refresh_from_db()
        self.assertEqual((abandoned.status, abandoned.error_type), ('failed', 'Interrompida'))
        self.assertEqual(run.status, JobRun.Status.SUCCESS)


class BoundedListExportTests(SimpleTestCase):
    def client_for(self, body, status=200):
        def respond(request):
            if request.url.path.endswith('/oauth/token'):
                return httpx.Response(200, json={'access_token': 't', 'expires_in': 86400})
            return httpx.Response(status, content=body)
        return FiplanClient(
            username='u', password='p', transport=httpx.MockTransport(respond), token_cache={},
        )

    def test_reads_a_list_within_the_limit(self):
        with self.client_for(b'[{"a": 1}, {"a": 2}]') as client:
            self.assertEqual(client.get_contracts('2026-01-01', '2026-12-31'), [{'a': 1}, {'a': 2}])

    def test_rejects_an_object_and_a_body_over_the_limit(self):
        with self.client_for(b'{"content": []}') as client:
            with self.assertRaisesMessage(ValueError, 'não devolveu uma lista'):
                client.get_dailies_export(2026)
        with patch.dict(EXPORT_LIMITS, {'contracts': 10}):
            with self.client_for(b'[' + b'1,' * 20 + b'1]') as client:
                with self.assertRaisesMessage(ValueError, 'tamanho máximo'):
                    client.get_contracts('2026-01-01', '2026-12-31')


class WorkflowFileTests(SimpleTestCase):
    """O log de um repositório público não pode receber segredos nem entrada do usuário."""

    path = Path(__file__).resolve().parent.parent / '.github' / 'workflows' / 'coletas.yml'
    EXPRESSION = re.compile(r'\$\{\{.*?\}\}')

    def lines(self):
        return self.path.read_text().splitlines()

    def collect_step(self):
        lines = self.lines()
        return lines[next(n for n, line in enumerate(lines) if line.strip() == '- name: Coletar'):]

    def test_schedule_is_gated_and_runs_one_collection_at_a_time(self):
        text = self.path.read_text()
        for expected in ("cron: '23 11 * * *'", "vars.COLETAS_ATIVAS == 'true'", 'cancel-in-progress: false',
                         'timeout-minutes: 60', 'python manage.py run_due_jobs', 'persist-credentials: false'):
            self.assertIn(expected, text)
        # O horário não pode ser cheio: é quando o GitHub mais atrasa as execuções.
        self.assertNotRegex(text, r"cron: '0 ")

    def test_only_scheduled_and_manual_triggers_with_read_only_permissions(self):
        text = self.path.read_text()
        for trigger in ('pull_request', 'pull_request_target', 'issue_comment', 'workflow_run', 'push:'):
            self.assertNotIn(trigger, text)
        self.assertEqual([line for line in self.lines() if 'permissions' in line or ': write' in line
                          or ': read' in line], ['permissions:', '  contents: read'])

    def test_secrets_exist_only_in_the_collection_step(self):
        lines = self.lines()
        step_start = len(lines) - len(self.collect_step())
        for number, line in enumerate(lines):
            if 'secrets.' in line:
                self.assertGreaterEqual(number, step_start, f'segredo fora do passo, linha {number + 1}')
                self.assertRegex(line, r'^\s+[A-Z_]+: \$\{\{ secrets\.[A-Z_]+ \}\}$')

    def test_expressions_never_reach_shell_commands_or_logs(self):
        lines = self.lines()
        run_blocks = [n for n, line in enumerate(lines) if line.strip().startswith('run:')]
        for start in run_blocks:
            body = [lines[start]]
            for line in lines[start + 1:]:
                if line and not line.startswith(' ' * 12):
                    break
                body.append(line)
            self.assertFalse([line for line in body if self.EXPRESSION.search(line)])
        for forbidden in ('echo', 'set -x', '--traceback', '-v 3', 'ACTIONS_STEP_DEBUG'):
            self.assertFalse([line for line in lines if forbidden in line], forbidden)
        # A entrada do usuário só entra por FORCE_JOB e sempre entre aspas.
        self.assertEqual([line.strip() for line in lines if 'inputs.' in line], ['FORCE_JOB: ${{ inputs.job }}'])
        self.assertIn('python manage.py run_job "$FORCE_JOB"', self.path.read_text())

    def test_manual_choices_match_the_registered_jobs(self):
        lines = self.lines()
        start = next(n for n, line in enumerate(lines) if line.strip() == 'options:')
        options = []
        for line in lines[start + 1:]:
            if not line.strip().startswith('- '):
                break
            options.append(line.strip()[2:].strip("'"))
        self.assertEqual(sorted(option for option in options if option), sorted(name for name in JOBS if name != 'fonte-sonda'))

    def test_every_job_flag_can_be_set_from_the_repository_variables(self):
        text = self.path.read_text()
        for flag in ('FIPLAN_AUTO_SYNC_ENABLED', 'FIPLAN_REVENUE_AUTO_SYNC_ENABLED', 'FIPLAN_PAYROLL_AUTO_SYNC_ENABLED',
                     'FIPLAN_CONTRACTS_AUTO_SYNC_ENABLED', 'FIPLAN_DAILIES_AUTO_SYNC_ENABLED',
                     'FIPLAN_PAYMENTS_AUTO_SYNC_ENABLED', 'FIPLAN_SYNC_INTERVAL_MINUTES'):
            self.assertIn(f'{flag}: ${{{{ vars.{flag} ||', text)
