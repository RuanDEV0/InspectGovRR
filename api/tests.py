import os
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from integrations.jobs import JOBS
from integrations.models import JobRun, JobSetting
from pagamentos.models import PaymentMonth
from pagamentos.tests import local_moment, publish

TOKEN = 'token-de-teste-com-mais-de-24-caracteres'


@override_settings(STATUS_API_TOKEN=TOKEN)
class StatusApiTests(TestCase):
    url = reverse('api:status')

    def get(self, token=TOKEN):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {token}'} if token else {}
        return self.client.get(self.url, **headers)

    def test_requires_the_token_and_stays_hidden_without_configuration(self):
        for token in ('', 'errado', TOKEN[:-1]):
            with self.subTest(token=token):
                response = self.get(token)
                self.assertEqual((response.status_code, response['WWW-Authenticate']), (401, 'Bearer'))
                self.assertEqual(response['Cache-Control'], 'no-store')
        with override_settings(STATUS_API_TOKEN=''):
            self.assertEqual(self.get('').status_code, 404)
        with override_settings(STATUS_API_TOKEN='curto'):
            self.assertEqual(self.get('curto').status_code, 404)
        self.assertEqual(self.client.post(self.url, HTTP_AUTHORIZATION=f'Bearer {TOKEN}').status_code, 405)

    def signal(self, enabled=('pagamentos', 'unidades'), seen_at=None):
        """Simula o que o agendador grava a cada passada."""
        for name in JOBS:
            JobSetting.objects.update_or_create(job=name, defaults={
                'enabled': name in enabled, 'interval_seconds': 86400, 'seen_at': seen_at or timezone.now(),
            })

    def test_reports_jobs_and_flags_failures_and_late_runs(self):
        self.signal()
        body = self.get().json()
        self.assertFalse(body['ok'])  # as coletas habilitadas ainda nunca rodaram
        by_name = {item['nome']: item for item in body['coletas']}
        self.assertEqual(by_name['pagamentos']['situacao'], 'nunca_executada')
        self.assertTrue(by_name['pagamentos']['atrasada'])
        self.assertFalse(by_name['receita']['habilitada'])
        self.assertFalse(by_name['receita']['com_problema'])

        for name in ('pagamentos', 'unidades'):
            JobRun.objects.create(job=name, status='success', finished_at=timezone.now())
        self.assertTrue(self.get().json()['ok'])

        JobRun.objects.create(job='pagamentos', status='failed', error_type='ConnectError', finished_at=timezone.now())
        body = self.get().json()
        failed = {item['nome']: item for item in body['coletas']}['pagamentos']
        self.assertEqual((body['ok'], failed['situacao'], failed['tipo_de_erro']), (False, 'failed', 'ConnectError'))

        JobRun.objects.all().delete()
        old = JobRun.objects.create(job='unidades', status='success')
        JobRun.objects.filter(pk=old.pk).update(started_at=timezone.now() - timedelta(days=3))
        JobRun.objects.create(job='pagamentos', status='success')
        late = {item['nome']: item for item in self.get().json()['coletas']}
        self.assertTrue(late['unidades']['atrasada'])
        self.assertFalse(late['pagamentos']['atrasada'])

    def test_failure_is_seen_even_though_the_web_has_no_job_flags(self):
        """O ambiente do web não habilita nada; vale o que o agendador gravou."""
        self.signal(enabled=('pagamentos',))
        JobRun.objects.create(job='pagamentos', status='failed', error_type='ConnectError')
        with patch.dict(os.environ, {'FIPLAN_PAYMENTS_AUTO_SYNC_ENABLED': 'False'}):
            body = self.get().json()
        self.assertFalse(body['ok'])
        self.assertTrue({item['nome']: item for item in body['coletas']}['pagamentos']['com_problema'])

    def test_alerts_when_the_scheduler_stops_reporting(self):
        self.assertEqual(self.get().json()['agendador'], {'ultimo_sinal_em': None, 'sem_sinal': True})
        self.signal(enabled=(), seen_at=timezone.now() - timedelta(days=3))
        body = self.get().json()
        self.assertTrue(body['agendador']['sem_sinal'])
        self.assertFalse(body['ok'])
        self.signal(enabled=())
        body = self.get().json()
        self.assertFalse(body['agendador']['sem_sinal'])
        self.assertTrue(body['ok'])

    def test_lists_months_with_failed_updates(self):
        self.signal(enabled=())
        period = publish(2026, 1, [('20101', '1.00', '', '')])
        period.failed_at, period.failure_type = timezone.now(), 'ValueError'
        period.save()
        body = self.get().json()
        self.assertFalse(body['ok'])
        self.assertEqual(body['pagamentos']['meses_com_falha'][0]['tipo_de_erro'], 'ValueError')
        self.assertEqual(body['pagamentos']['anos_publicados'], [2026])


class PaymentsApiTests(TestCase):
    def load(self):
        publish(2025, 1, [('20101', '100.00', '33903900', ''), ('90001', '50.00', '31901100', 'Folha de Pagamento')])
        publish(2025, 2, [('20101', '200.00', '33903900', '')])
        publish(2026, 1, [('20101', '150.00', '33903900', ''), ('20101', '50.00', '31901100', 'Folha de Pagamento')])
        publish(2026, 2, [('20101', '100.00', '33903900', '')])
        publish(2026, 3, [('20101', '5.00', '33903900', '')], collected=local_moment(2026, 3, 12))

    def test_summary_marks_every_number_as_calculated_by_the_portal(self):
        self.load()
        response = self.client.get(reverse('api:payments-summary'), {'ano': '2026'})
        body = response.json()
        self.assertEqual(response['Cache-Control'], 'public, max-age=3600')
        self.assertEqual(body['origem']['valor'], 'calculado_pelo_portal')
        self.assertEqual(body['periodo'], {'ano': 2026, 'mes_inicial': 1, 'mes_final': 3})
        self.assertTrue(body['mes_final_em_andamento'])
        self.assertEqual((body['total'], body['pagamentos_registrados']), ('305.00', 4))
        self.assertEqual((body['folha']['valor'], body['folha']['de_cada_100']), ('50.00', '16.39'))
        self.assertEqual([row['valor'] for row in body['por_mes']], ['200.00', '100.00', '5.00'])
        self.assertEqual(body['por_tipo_de_despesa'][0]['codigo_natureza'], '33903900')
        self.assertIn('total', body['formulas'])
        self.assertNotIn('cpf', response.content.decode().lower())

    def test_summary_without_data_and_with_invalid_year(self):
        url = reverse('api:payments-summary')
        self.assertEqual(self.client.get(url).status_code, 404)
        self.load()
        self.assertEqual(self.client.get(url, {'ano': 'abc'}).json()['erro'], 'PAGAMENTOS-FILTRO')
        self.assertEqual(self.client.get(url, {'ano': 'abc'}).status_code, 400)
        self.assertEqual(self.client.get(url, {'ano': '2024'}).status_code, 404)
        self.assertEqual(self.client.get(url).json()['periodo']['ano'], 2026)

    def test_comparison_matches_the_page_and_keeps_money_as_text(self):
        self.load()
        response = self.client.get(reverse('api:payments-comparison'), {'ano': '2025'})
        body = response.json()
        self.assertEqual((body['ano_atual'], body['ano_de_referencia']), (2026, 2025))
        self.assertEqual(body['meses_comparados'], {'primeiro': 1, 'ultimo': 2})
        total = body['total']
        self.assertEqual((total['atual'], total['referencia'], total['diferenca']), ('300.00', '350.00', '-50.00'))
        self.assertEqual((total['sentido'], total['variacao_percentual']), ('a menos', '-14.3'))
        self.assertEqual(body['origem']['valor'], 'calculado_pelo_portal')
        self.assertEqual(body['formulas']['correcao_pela_inflacao'], 'não há')
        self.assertEqual((body['folha']['diferenca'], body['folha']['sentido']), ('0.00', None))
        self.assertEqual(len(body['avisos']), 1)
        page = self.client.get(reverse('pagamentos:compare'), {'ano': '2025'})
        self.assertEqual(page.context['data']['total']['current'], Decimal(total['atual']))

    def test_summary_flags_a_failed_month_even_when_it_is_not_published(self):
        self.load()
        PaymentMonth.objects.create(year=2026, month=4, failed_at=timezone.now(), failure_type='ValueError')
        body = self.client.get(reverse('api:payments-summary'), {'ano': '2026'}).json()
        self.assertTrue(body['atualizacao_pendente'])

    def test_trailing_slash_is_optional(self):
        self.load()
        for path in ('/api/v1/pagamentos/resumo', '/api/v1/pagamentos/resumo/', '/api/v1/pagamentos/comparacao/'):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_comparison_errors(self):
        url = reverse('api:payments-comparison')
        self.assertEqual(self.client.get(url).status_code, 404)
        self.load()
        response = self.client.get(url, {'ano': '2024'})
        self.assertEqual((response.status_code, response.json()['erro']), (400, 'COMPARACAO-FILTRO'))
        self.assertIn('2025', response.json()['mensagem'])
