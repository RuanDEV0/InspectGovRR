from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import ijson
from django.test import SimpleTestCase, TestCase
from django.urls import reverse, reverse_lazy
from django.utils import timezone

from integrations.fiplan_api.client import FiplanClient
from portal.formatting import LOCAL_TIME_ZONE

from .comparison import change
from .models import Payment, PaymentMonth
from .probe import check_filters, probe_month, summarize
from .selectors import PAYROLL
from .services import PaymentSyncError, refresh_payments, sync_payments, verify_payments

TODAY = date(2026, 2, 20)
CPF = '123.456.789-09'
SEI_LINK = (
    'https://sei.rr.gov.br/sei/processo_acesso_externo_consulta.php'
    '?id_acesso_externo=12345&infra_hash=abcdef0123456789abcdef0123456789'
)


def row(number=20601000126000001, month=1, unit='20601', **extra):
    return {
        'dataPagamento': date(2026, month, 2).isoformat(),
        'valorPagamento': '100.20',
        'codUnidadeOrcamentaria': unit,
        'descUnidadeOrcamentaria': 'Fundo Estadual de Saúde' if unit == '20601' else 'Órgão de teste',
        'codNaturezaDespesa': 33903000,
        'descNaturezaDespesa': 'MATERIAL DE CONSUMO',
        'cpfCnpjCredor': '12345678000199',
        'nomeCredor': 'Empresa de teste',
        'numeroPagamento': number,
        'linkDeAcesso': SEI_LINK,
        'numeroProcesso': '20101.00000001/2026.23',
        **extra,
    }


class FixtureAPI:
    def __init__(self, months, counts=None, filtered=True):
        self.months = months
        self.counts = counts or {}
        self.filtered = filtered
        self.requested = []

    def iter_payments_export(self, filters):
        month, year = filters['mesInicio'], filters['anoInicio']
        period = {'anoInicio': year, 'anoFinal': year, 'mesInicio': month, 'mesFinal': month}
        assert period.items() <= filters.items()
        # filtered=False imita uma fonte que ignora os filtros além do período.
        assert self.filtered is False or filters == period
        key = month if year == 2026 else (year, month)
        self.requested.append(key)
        return self.months.get(key, [])

    def get_payments_page(self, filters):
        rows = self.iter_payments_export(filters)
        self.requested.pop()
        key = filters['mesInicio'] if filters['anoInicio'] == 2026 else (filters['anoInicio'], filters['mesInicio'])
        return {'number': 0, 'totalElements': self.counts.get(key, len(rows)), 'content': rows[:1]}


class PaymentClientTests(SimpleTestCase):
    def test_export_renews_token_and_keeps_cents(self):
        calls = []

        def respond(request):
            if request.url.path.endswith('/oauth/token'):
                return httpx.Response(200, json={'access_token': f'token-{len(calls)}'})
            calls.append(request)
            if len(calls) == 1:
                return httpx.Response(401)
            return httpx.Response(200, content=b'[{"valorPagamento": 123.45}]')

        with FiplanClient(username='test', password='test', transport=httpx.MockTransport(respond)) as client:
            result = list(client.iter_payments_export({'mesInicio': 1}))
        self.assertEqual(result[0]['valorPagamento'], Decimal('123.45'))
        self.assertEqual(calls[1].url.path, '/transparencia/api/v1/pagamento/json')
        self.assertEqual(calls[1].url.params['mesInicio'], '1')
        self.assertEqual(calls[1].headers['Authorization'], 'Bearer token-1')


class StreamedExportTests(SimpleTestCase):
    def client_for(self, body, **options):
        def respond(request):
            if request.url.path.endswith('/oauth/token'):
                self.tokens += 1
                return httpx.Response(200, json={'access_token': 'token'})
            return httpx.Response(200, content=body)

        self.tokens = getattr(self, 'tokens', 0)
        return FiplanClient(username='test', password='test', transport=httpx.MockTransport(respond), **options)

    def read(self, body, max_bytes=1024):
        with self.client_for(body) as client:
            return list(client.iter_export('/x', max_bytes=max_bytes))

    def test_accepts_only_a_complete_list_within_the_limit(self):
        self.assertEqual(self.read(b'  [{"a": 1}, {"a": 2}]'), [{'a': 1}, {'a': 2}])
        self.assertEqual(self.read(b'[]'), [])
        for body in (b'', b'{"erro": "x"}', b'[{"a": 1}', b'[{"a": 1}] []'):
            with self.subTest(body=body), self.assertRaises((ValueError, ijson.JSONError)):
                self.read(body)
        with self.assertRaisesMessage(ValueError, 'acima do limite'):
            self.read(b'[' + b'1,' * 600 + b'1]')

    def test_token_is_reused_until_it_expires(self):
        cache = {}
        for _ in range(2):
            with self.client_for(b'[]', token_cache=cache) as client:
                list(client.iter_export('/x', max_bytes=10))
        self.assertEqual(self.tokens, 1)
        cache['test'] = ('token', 0)
        with self.client_for(b'[]', token_cache=cache) as client:
            list(client.iter_export('/x', max_bytes=10))
        self.assertEqual(self.tokens, 2)


class PaymentSyncTests(TestCase):
    def published(self):
        return [(row.month, row.record_count, row.total) for row in PaymentMonth.published(2026)]

    def test_publishes_months_and_replaces_rows_without_keeping_copies(self):
        api = FixtureAPI({
            1: [row(), row(20601000126000002, valorPagamento='0')],
            2: [row(20601000126000003, month=2, valorPagamento='-0.20')],
        })
        for _ in range(2):
            sync_payments(today=TODAY, client=api)
        self.assertEqual(self.published(), [(1, 2, Decimal('100.20')), (2, 1, Decimal('-0.20'))])
        self.assertEqual(Payment.objects.count(), 3)

    def test_failed_month_keeps_its_previous_version_and_is_marked(self):
        sync_payments(today=TODAY, client=FixtureAPI({1: [row()], 2: [row(month=2)]}))
        before = PaymentMonth.objects.get(month=2).fetched_at
        changed = FixtureAPI({1: [row(valorPagamento='1.00')], 2: [row(month=2, valorPagamento='2.00')]}, {2: 2})
        with self.assertRaisesMessage(PaymentSyncError, 'mês 02 (ValueError)'):
            sync_payments(today=TODAY, client=changed)
        self.assertEqual(self.published(), [(1, 1, Decimal('1.00')), (2, 1, Decimal('100.20'))])
        second = PaymentMonth.objects.get(month=2)
        self.assertEqual((second.fetched_at, second.failure_type), (before, 'ValueError'))
        self.assertIsNotNone(second.failed_at)
        self.assertEqual(Payment.objects.get(month=second).amount, Decimal('100.20'))

    def test_year_is_published_only_up_to_the_first_missing_month(self):
        with self.assertRaises(PaymentSyncError):
            sync_payments(today=TODAY, client=FixtureAPI({2: [row(month=2)]}, {1: 1}))
        self.assertEqual(PaymentMonth.published(2026), [])
        self.assertEqual(PaymentMonth.published_years(), [])
        self.assertContains(self.client.get(reverse('pagamentos:index')), 'Ainda não há dados importados')

    def test_refuses_invalid_rows_instead_of_silently_removing_them(self):
        for rows in ([row(), row()], [row(month=2)], [row(valorPagamento='NaN')], [row(valorPagamento='1.001')]):
            with self.subTest(rows=rows), self.assertRaises(PaymentSyncError):
                sync_payments(today=TODAY, month_end=1, client=FixtureAPI({1: rows}))
        self.assertFalse(PaymentMonth.objects.filter(fetched_at__isnull=False).exists())
        self.assertFalse(Payment.objects.exists())

    def test_discards_personal_and_untrusted_fields(self):
        sync_payments(today=TODAY, month_end=1, client=FixtureAPI({1: [
            row(cpfCnpjCredor=CPF, nomeCredor='Pessoa identificável', descPagamento=CPF),
            row(20601000126000002, linkDeAcesso='https://sei.rr.gov.br.example.org/?cpf=' + CPF),
        ]}))
        person = Payment.objects.get(creditor_kind='person')
        self.assertEqual((person.creditor_name, person.process, person.process_url), ('', '', ''))
        self.assertEqual(Payment.objects.get(creditor_kind='company').process_url, '')
        sync_payments(today=TODAY, month_end=1, client=FixtureAPI({1: [
            row(cpfCnpjCredor='***.***.***-09', nomeCredor='Pessoa identificável'),
            row(20601000126000002, cpfCnpjCredor='null', nomeCredor='Sem documento'),
        ]}))
        self.assertEqual(list(Payment.objects.order_by('number').values_list('creditor_kind', 'creditor_name')),
                         [('person', ''), ('', '')])
        response = self.client.get(reverse('pagamentos:index'))
        self.assertContains(response, 'Pessoa física')
        self.assertContains(response, 'Não informado no registro')
        self.assertNotContains(response, CPF)
        self.assertNotContains(response, 'Pessoa identificável')
        self.assertNotContains(response, 'rr.gov.br.example.org')


class PaymentScheduleTests(TestCase):
    """Quais meses cada job pede à fonte."""

    def load(self, api, **options):
        sync_payments(client=api, **options)
        api.requested.clear()

    def test_daily_job_collects_missing_and_recent_months_only(self):
        today = date(2026, 5, 10)
        api = FixtureAPI({month: [row(month=month)] for month in range(1, 6)})
        self.load(api, today=today, month_end=2)
        refresh_payments(client=api, today=today)
        # Os meses quentes vêm antes dos que faltam.
        self.assertEqual(api.requested, [4, 5, 3])
        api.requested.clear()
        refresh_payments(client=api, today=today)
        self.assertEqual(api.requested, [4, 5])

    def test_january_still_updates_december_of_a_loaded_year(self):
        december = {'dataPagamento': '2025-12-02'}
        api = FixtureAPI({(2025, 12): [row(**december)], 1: [row()]})
        refresh_payments(client=api, today=date(2026, 1, 10))
        self.assertEqual(api.requested, [1])
        PaymentMonth.objects.create(year=2025, month=12, fetched_at=timezone.now())
        api.requested.clear()
        refresh_payments(client=api, today=date(2026, 1, 10))
        # O ano anterior já carregado também recebe os meses que lhe faltam.
        self.assertEqual(api.requested, [1, (2025, 12), *((2025, month) for month in range(1, 12))])

    def load_until_october(self):
        api = FixtureAPI({month: [row(month=month)] for month in range(1, 11)})
        sync_payments(client=api, today=date(2026, 10, 20))
        return api

    def test_a_failing_month_does_not_block_other_years_or_older_gaps(self):
        self.load_until_october()
        january = {'dataPagamento': '2027-01-02'}
        api = FixtureAPI({(2027, 1): [row(**january)], 11: [row(month=11)], 12: [row(month=12)]}, {12: 5})
        with self.assertRaisesMessage(PaymentSyncError, 'mês 12'):
            refresh_payments(client=api, today=date(2027, 1, 10))
        self.assertEqual([row.month for row in PaymentMonth.published(2027)], [1])
        # Novembro, que faltava em 2026, foi coletado mesmo com dezembro falhando.
        self.assertEqual([row.month for row in PaymentMonth.published(2026)], list(range(1, 12)))

    def test_missing_months_of_the_previous_year_are_completed_later(self):
        self.load_until_october()
        api = FixtureAPI({11: [row(month=11)], 12: [row(month=12)], (2027, 2): [row(dataPagamento='2027-02-02')]})
        refresh_payments(client=api, today=date(2027, 2, 10))
        self.assertEqual([row.month for row in PaymentMonth.published(2026)], list(range(1, 13)))

    def test_refuses_an_empty_answer_for_a_month_that_had_records(self):
        months = {1: [row()]}
        api = FixtureAPI(months)
        sync_payments(today=TODAY, month_end=1, client=api)
        months[1] = []
        with self.assertRaisesMessage(PaymentSyncError, 'mês 01 (ValueError)'):
            sync_payments(today=TODAY, month_end=1, client=api)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertIsNotNone(PaymentMonth.objects.get(month=1).failed_at)
        sync_payments(today=TODAY, month_end=1, client=api, accept_empty=True)
        month = PaymentMonth.objects.get(month=1)
        self.assertEqual((month.record_count, month.failed_at, Payment.objects.count()), (0, None, 0))

    def test_a_year_without_records_is_not_announced(self):
        sync_payments(today=TODAY, month_end=1, client=FixtureAPI({1: []}))
        self.assertEqual(PaymentMonth.published_years(), [])
        self.assertContains(self.client.get(reverse('pagamentos:index')), 'Ainda não há dados importados')

    def test_verification_goes_on_after_a_month_that_always_fails(self):
        today = date(2026, 5, 10)
        months = {month: [row(month=month)] for month in range(1, 6)}
        api = FixtureAPI(months)
        self.load(api, today=today)
        months[2] = [row(month=2), row(20601000126000002, month=2)]
        months[1] = [row(month=2)]  # data fora do mês: a recoleta de janeiro sempre falha
        with self.assertRaisesMessage(PaymentSyncError, 'mês 01'):
            verify_payments(client=api, today=today)
        self.assertEqual(PaymentMonth.objects.get(month=2).record_count, 2)
        api.requested.clear()
        # Janeiro falhou, então o rodízio passa ao próximo mês em vez de insistir nele.
        self.assertEqual(verify_payments(client=api, today=today)['recollected'], ['2026-03'])

    def test_verification_recollects_changed_count_and_rotates_values(self):
        today = date(2026, 5, 10)
        months = {month: [row(month=month)] for month in range(1, 6)}
        api = FixtureAPI(months)
        self.load(api, today=today)
        months[2] = [row(month=2), row(20601000126000002, month=2)]
        months[1] = [row(valorPagamento='7.00')]
        result = verify_payments(client=api, today=today)
        # Meses 4 e 5 são quentes; o 2 mudou a contagem e o 1 é o mais antigo do rodízio.
        self.assertEqual(result, {'checked': 3, 'recollected': ['2026-02', '2026-01'],
                                  'totals_changed': ['2026-02', '2026-01']})
        self.assertEqual(api.requested, [2, 1])
        api.requested.clear()
        self.assertEqual(verify_payments(client=api, today=today)['recollected'], ['2026-03'])

    def test_verification_without_change_only_records_the_check(self):
        today = date(2026, 5, 10)
        api = FixtureAPI({month: [row(month=month)] for month in range(1, 6)})
        self.load(api, today=today)
        before = PaymentMonth.objects.get(month=3).verified_at
        result = verify_payments(client=api, today=today)
        self.assertEqual((result['recollected'], result['totals_changed']), (['2026-01'], []))
        third = PaymentMonth.objects.get(month=3)
        self.assertGreater(third.verified_at, before)
        self.assertLess(third.fetched_at, third.verified_at)


class PaymentPageTests(TestCase):
    def test_shows_no_collection_and_invalid_filter_separately(self):
        url = reverse('pagamentos:index')
        self.assertContains(self.client.get(url), 'Ainda não há dados importados')
        self.assertContains(self.client.get(url, {'ano': 'inválido'}), 'Filtro inválido', status_code=400)

    def test_following_health_and_nature_keeps_correct_total_and_source(self):
        sync_payments(today=TODAY, client=FixtureAPI({
            1: [row(), row(13101000126000001, unit='13101', valorPagamento='200.40')],
            2: [row(20601000126000002, month=2, codNaturezaDespesa=33903900,
                    descNaturezaDespesa='SERVIÇOS DE TERCEIROS', valorPagamento='70.00')],
        }))
        url = reverse('pagamentos:index')
        response = self.client.get(url, {'ano': '2026', 'area': 'saude', 'despesa': '33903000'})
        self.assertContains(response, 'Para onde foi o dinheiro público?')
        self.assertContains(response, 'Materiais de consumo')
        self.assertContains(response, 'Consultar processo no SEI')
        self.assertEqual(response.context['total'], Decimal('100.20'))
        self.assertEqual(response.context['record_count'], 1)
        response = self.client.get(url, {'ano': '2026', 'area': 'outros'})
        self.assertEqual(response.context['total'], Decimal('200.40'))
        response = self.client.get(url, {'ano': '2026', 'area': 'saude', 'despesa': '33903000', 'mes': '2'})
        self.assertContains(response, 'Sem registros neste recorte')
        self.assertIsNone(response.context['total'])
        self.assertEqual(self.client.get(url, {'ano': '2026', 'mes': '3'}).status_code, 400)
        self.assertEqual(self.client.get(url, {'ano': '2026', 'credor': 'a\x00b'}).status_code, 400)

    def test_failed_update_displays_previous_collection_and_filters_survive_pagination(self):
        records = [row(20601000126000001 + i) for i in range(16)]
        sync_payments(today=TODAY, month_end=1, client=FixtureAPI({1: records}))
        with self.assertRaises(PaymentSyncError):
            sync_payments(today=TODAY, client=FixtureAPI({1: records}, {2: 1}))
        url = reverse('pagamentos:index')
        summary = self.client.get(url, {'ano': '2026', 'area': 'saude'})
        self.assertContains(summary, 'A última atualização não foi concluída')
        response = self.client.get(url, {'ano': '2026', 'area': 'saude', 'ver': 'registros'})
        self.assertContains(response, 'A última atualização não foi concluída')
        self.assertIn('area=saude', response.context['next_url'])
        self.assertIn('ver=registros', response.context['next_url'])
        self.assertEqual(response.context['record_count'], 16)

    def test_landing_summarizes_state_and_compares_areas(self):
        sync_payments(today=TODAY, month_end=1, client=FixtureAPI({1: [
            row(valorPagamento='300.00'),
            row(20601000126000002, codNaturezaDespesa=33913900, descNaturezaDespesa='SERVIÇOS', valorPagamento='100.00'),
            row(20601000126000003, cpfCnpjCredor=CPF, nomeCredor='Pessoa identificável', valorPagamento='900.00',
                codNaturezaDespesa=31901100, descNaturezaDespesa='VENCIMENTOS', descTipoDespesa='Folha de Pagamento'),
            row(13101000126000001, unit='13101', valorPagamento='700.00'),
        ]}))
        url = reverse('pagamentos:index')
        response = self.client.get(url, {'ano': '2026', 'mes': '1'})
        insight = response.context['insight']
        self.assertEqual((insight['days'], insight['per_day'], insight['internal']),
                         (31, Decimal('64.52'), Decimal('100.00')))
        self.assertEqual(insight['top'][0].amount, Decimal('900.00'))
        rows = response.context['breakdown']['rows']
        self.assertEqual([(item['title'], item['total'], item['share']) for item in rows], [
            ('Saúde', Decimal('1300.00'), Decimal('65.00')),
            ('Segurança pública', None, None),
            ('Educação', None, None),
            ('Demais órgãos', Decimal('700.00'), Decimal('35.00')),
        ])
        self.assertContains(response, 'Por área')
        self.assertContains(response, 'Sem registros no período')
        self.assertContains(response, 'style="width: 65.00%"')
        self.assertNotContains(response, 'Pessoa identificável')

        health = self.client.get(url, {'ano': '2026', 'mes': '1', 'area': 'saude'}).context
        self.assertEqual(
            (health['insight']['total'], health['insight']['of_state'], health['insight']['payroll_share']),
            (Decimal('1300.00'), Decimal('65.00'), Decimal('69.23')),
        )
        self.assertEqual([(item['title'], item['total']) for item in health['recipients']],
                         [('Empresa de teste', Decimal('400.00'))])

    def test_area_panel_leads_to_recipient_records_sorted_by_value(self):
        sync_payments(today=TODAY, client=FixtureAPI({
            1: [row(valorPagamento='300.00'), row(20601000126000002, nomeCredor='Outra empresa', valorPagamento='50.00')],
            2: [row(20601000126000003, month=2, valorPagamento='900.00')],
        }))
        url = reverse('pagamentos:index')
        response = self.client.get(url, {'ano': '2026', 'area': 'saude'})
        insight = response.context['insight']
        self.assertEqual([item['total'] for item in insight['months']], [Decimal('350.00'), Decimal('900.00')])
        self.assertEqual(insight['peak_month']['name'], 'Fevereiro')
        self.assertContains(response, 'Quem mais recebeu fora da folha de pagamento?')
        self.assertIn('credor=Empresa+de+teste', response.context['recipients'][0]['url'])
        response = self.client.get(url, {'ano': '2026', 'area': 'saude', 'credor': 'Empresa de teste'})
        self.assertIsNone(response.context['insight'])
        self.assertEqual((response.context['total'], response.context['record_count']), (Decimal('1200.00'), 2))
        self.assertEqual([payment.amount for payment in response.context['page']],
                         [Decimal('900.00'), Decimal('300.00')])
        recent = self.client.get(url, {'ano': '2026', 'area': 'todos', 'ordem': 'recentes'})
        self.assertEqual(recent.context['page'][0].amount, Decimal('900.00'))
        self.assertEqual(self.client.get(url, {'ano': '2026', 'ordem': 'x'}).status_code, 400)

    def test_parts_are_skipped_when_a_sum_is_negative(self):
        sync_payments(today=TODAY, month_end=1, client=FixtureAPI({1: [
            row(), row(20601000126000002, codNaturezaDespesa=33903900, valorPagamento='-0.20'),
        ]}))
        response = self.client.get(reverse('pagamentos:index'), {'area': 'saude'})
        rows = response.context['breakdown']['rows']
        self.assertEqual([(item['share'], item['width']) for item in rows], [(None, ''), (None, '')])
        self.assertNotContains(response, 'de cada R$ 100 da área')


class SourceProbeTests(SimpleTestCase):
    def test_digest_ignores_order_and_report_shows_changed_month(self):
        first = [row(), row(20601000126000002, valorPagamento='50.00')]
        record = probe_month(FixtureAPI({1: first}), 2026, 1)
        self.assertEqual((record['count'], record['rows'], record['total']), (2, 2, '150.20'))
        reordered = probe_month(FixtureAPI({1: first[::-1]}), 2026, 1)
        self.assertEqual(record['digest'], reordered['digest'])
        changed = probe_month(FixtureAPI({1: [first[0]]}), 2026, 1)
        summary = summarize([
            {'kind': 'month', 'at': f'2026-02-0{day}T07:00:00', **item}
            for day, item in enumerate((record, reordered, changed), start=1)
        ])
        self.assertEqual(summary['months'][(2026, 1)]['changes'],
                         [{'at': '2026-02-03', 'count': -1, 'total': '-50.00'}])

    def test_probe_keeps_no_record_fields_and_reports_only_error_type(self):
        record = probe_month(FixtureAPI({1: [row(nomeCredor='Empresa de teste')]}), 2026, 1)
        self.assertNotIn('Empresa', str(record))
        failed = probe_month(FixtureAPI({1: [row(month=2)]}), 2026, 1)
        self.assertEqual(failed['error'], 'ValueError')

    def test_filter_check_reports_records_the_source_did_not_filter(self):
        rows = [row(), row(13101000126000001, unit='13101')]
        results = check_filters(FixtureAPI({1: rows}, filtered=False), 2026, 1)
        unit = next(item for item in results if item['filter'] == 'codUnidadeOrcamentaria')
        self.assertEqual((unit['expected'], unit['rows'], unit['missing'], unit['extra']), (1, 2, 0, 1))


def local_moment(year, month, day):
    return datetime(year, month, day, 12, tzinfo=LOCAL_TIME_ZONE)


def publish(year, month, rows, *, collected=None):
    """Publica um mês pronto; por padrão, coletado depois do seu último dia."""
    collected = collected or local_moment(year + month // 12, month % 12 + 1, 5)
    period = PaymentMonth.objects.create(
        year=year, month=month, record_count=len(rows), total=sum(Decimal(item[1]) for item in rows),
        fetched_at=collected, verified_at=collected,
    )
    for number, (unit, amount, nature, expense) in enumerate(rows, 1):
        Payment.objects.create(
            month=period, paid_on=date(year, month, 10), amount=Decimal(amount), unit_code=unit,
            unit_name=f'Órgão {unit}', nature_code=nature, nature_name=f'Natureza {nature}',
            expense_type=expense, number=f'{year}{month}{number}',
        )
    return period


class PaymentSliceTests(TestCase):
    """Cada recorte abre no resumo; a lista de registros é pedida."""

    url = reverse_lazy('pagamentos:index')

    def load(self):
        publish(2026, 1, [
            ('20601', '600.00', '33903900', ''), ('20101', '100.00', '33903000', ''),
            ('17101', '200.00', '33903900', ''), ('17601', '50.00', '31901100', PAYROLL),
            ('13101', '40.00', '33903900', ''), ('19101', '0.00', '33903900', ''),
        ])

    def test_root_opens_with_totals_and_areas_without_a_record_list(self):
        self.load()
        response = self.client.get(self.url)
        self.assertEqual(response.context['breakdown']['title'], 'Por área')
        self.assertEqual([item['title'] for item in response.context['breakdown']['rows']],
                         ['Saúde', 'Segurança pública', 'Educação', 'Demais órgãos'])
        self.assertNotIn('page', response.context)
        self.assertNotContains(response, 'Todos os pagamentos deste recorte')
        self.assertContains(response, 'Ver os 6 registros')

    def test_zero_is_shown_as_value_and_absence_as_text(self):
        self.load()
        rows = self.client.get(self.url).context['breakdown']['rows']
        self.assertEqual((rows[1]['total'], rows[1]['value']), (Decimal('0.00'), 'R$ 0,00'))
        publish(2025, 1, [('20601', '1.00', '', '')])
        PaymentMonth.objects.filter(year=2025).delete()
        Payment.objects.filter(unit_code='19101').delete()
        rows = self.client.get(self.url, {'area': 'todos'}).context['breakdown']['rows']
        self.assertEqual((rows[1]['total'], rows[1]['value']), (None, 'Sem registros no período'))

    def test_a_single_unit_step_is_skipped(self):
        publish(2026, 1, [('20601', '10.00', '33903900', ''), ('13101', '5.00', '33903900', '')])
        response = self.client.get(self.url, {'area': 'saude'})
        self.assertEqual(response.context['breakdown']['title'], 'Por tipo de despesa')
        self.assertContains(response, 'Só este órgão tem registros no período: Órgão 20601.')
        self.assertEqual([step['label'] for step in response.context['trail']], ['Estado inteiro', 'Saúde'])
        self.assertIn('despesa=33903900', response.context['breakdown']['rows'][0]['url'])

    def test_old_list_addresses_stay_in_the_list_after_sorting_or_removing_the_month(self):
        self.load()
        for params in ({'ordem': 'recentes'}, {'pagina': '1', 'mes': '1'}):
            with self.subTest(params=params):
                context = self.client.get(self.url, {'area': 'saude', **params}).context
                urls = [context['by_value_url'], *[chip['url'] for chip in context['chips'] if chip.get('url')]]
                for url in urls:
                    self.assertTrue(self.client.get(self.url + url).context['listing'], url)

    def test_empty_period_keeps_the_agency_when_opening_all_months(self):
        self.load()
        publish(2026, 2, [('20601', '1.00', '33903900', '')])
        context = self.client.get(self.url, {'mes': '2', 'orgao': '13101'}).context
        self.assertIn('orgao=13101', context['all_months_url'])
        self.assertNotIn('mes=', context['all_months_url'])

    def test_expense_types_are_shown_per_hundred_when_the_split_is_by_area(self):
        self.load()
        response = self.client.get(self.url)
        self.assertEqual(response.context['slices']['parts'][0]['name'], response.context['nature_list'][0]['title'])
        self.assertContains(response, 'Cálculo do portal')
        self.assertIsNone(self.client.get(self.url, {'area': 'saude', 'orgao': '20601'}).context['slices'])

    def test_trail_keeps_year_and_month_on_every_level(self):
        self.load()
        response = self.client.get(self.url, {'ano': '2026', 'mes': '1', 'orgao': '17101'})
        trail = response.context['trail']
        self.assertEqual([step['label'] for step in trail], ['Estado inteiro', 'Educação', 'Órgão 17101'])
        self.assertEqual([step['url'] for step in trail[:2]], [
            '?ano=2026&mes=1#resumo', '?ano=2026&mes=1&area=educacao#resumo',
        ])
        self.assertTrue(trail[-1]['current'])
        self.assertEqual(response.context['breakdown']['title'], 'Por tipo de despesa')

    def test_year_without_area_rule_splits_by_unit(self):
        publish(2025, 1, [(f'1000{number}', f'{number}.00', '33903900', '') for number in range(1, 9)])
        response = self.client.get(self.url)
        breakdown = response.context['breakdown']
        self.assertEqual(breakdown['title'], 'Por órgão')
        self.assertEqual((len(breakdown['shown']), len(breakdown['rest'])), (6, 2))
        self.assertContains(response, 'Ver os demais (2)')

    def test_records_are_requested_and_old_addresses_still_open_them(self):
        publish(2026, 1, [('20601', '10.00', '33903900', '')] * 17)
        summary = self.client.get(self.url, {'area': 'saude'})
        self.assertEqual(summary.context['record_count'], 17)
        listing = self.client.get(self.url, {'area': 'saude', 'ver': 'registros'})
        self.assertEqual(listing.context['page'].paginator.count, 17)
        self.assertEqual(listing.context['trail'][-1]['label'], 'Registros')
        old = self.client.get(self.url, {'area': 'saude', 'pagina': '2'})
        self.assertEqual((old.context['page'].number, len(old.context['page'])), (2, 2))
        beyond = self.client.get(self.url, {'pagina': '99'})
        self.assertEqual(beyond.context['page'].number, 2)

    def test_rejects_unknown_parameters(self):
        self.load()
        for params in ({'ver': 'abc'}, {'credor': 'a\x00b'}, {'mes': '13'}, {'area': 'x'}, {'ordem': 'x'}):
            with self.subTest(params=params):
                self.assertContains(self.client.get(self.url, params), 'Filtro inválido', status_code=400)

    def test_current_month_is_marked_as_partial(self):
        publish(2026, 1, [('20601', '10.00', '33903900', '')], collected=local_moment(2026, 1, 20))
        response = self.client.get(self.url)
        self.assertEqual(response.context['period'], 'Janeiro de 2026 · janeiro parcial')
        self.assertEqual(response.context['month_rows'][-1]['tone'], 'muted')
        self.assertContains(response, 'mês em andamento')

    def test_changing_the_year_in_the_form_drops_the_previous_slice(self):
        self.load()
        publish(2025, 1, [('20601', '1.00', '', '')])
        response = self.client.get(self.url, {'ano': '2025', 'de': '2026', 'mes': '1', 'area': 'saude'})
        self.assertRedirects(response, f'{self.url}?ano=2025&mes=1')
        kept = self.client.get(self.url, {'ano': '2026', 'de': '2026', 'area': 'saude'})
        self.assertEqual(kept.status_code, 200)

    def test_page_without_data_has_no_numbers_index_or_record_link(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'Ainda não há dados importados')
        for key in ('figures', 'nav', 'records_url', 'how'):
            with self.subTest(key=key):
                self.assertNotIn(key, response.context)
        self.assertNotContains(response, 'como-ler')


class PaymentComparisonTests(TestCase):
    url = reverse_lazy('pagamentos:compare')

    def load(self):
        publish(2025, 1, [('20101', '100.00', '33903900', ''), ('90001', '50.00', '31901100', PAYROLL)])
        publish(2025, 2, [('20101', '200.00', '33903900', '')])
        publish(2025, 3, [('20101', '999.00', '33903900', '')])
        publish(2026, 1, [('20101', '150.00', '33903900', ''), ('90002', '70.00', '33909200', '')])
        publish(2026, 2, [('20101', '100.00', '33903900', '')])
        # Março de 2026 foi coletado durante o próprio mês: não entra na comparação.
        publish(2026, 3, [('20101', '5.00', '33903900', '')], collected=local_moment(2026, 3, 12))

    def test_compares_only_the_months_closed_in_both_years(self):
        self.load()
        response = self.client.get(self.url)
        self.assertEqual(response.context['period'], 'Janeiro a Fevereiro de 2026')
        self.assertEqual(response.context['previous_period'], 'Janeiro a Fevereiro de 2025')
        self.assertEqual(response.context['limits'], ['Março de 2026 fica de fora por ainda não ter coleta feita depois do fim do mês.'])
        total = response.context['data']['total']
        self.assertEqual((total['current'], total['previous']), (Decimal('320.00'), Decimal('350.00')))
        self.assertEqual((total['difference'], total['direction'], total['percent']),
                         (Decimal('30.00'), 'a menos', '8,6'))
        self.assertContains(response, 'Março de 2026 fica de fora')
        self.assertContains(response, 'sem correção pela inflação')

    def test_missing_code_is_not_shown_as_zero(self):
        self.load()
        data = self.client.get(self.url).context['data']
        natures = {row['code']: row for row in data['natures']}
        self.assertIsNone(natures['33909200']['previous'])
        self.assertIsNone(natures['33909200']['difference'])
        self.assertIsNone(natures['31901100']['current'])
        self.assertEqual([row['code'] for row in data['units']], ['20101'])
        self.assertEqual([row['label'] for row in data['units_only_current']], ['Órgão 90002'])
        self.assertEqual([row['label'] for row in data['units_only_previous']], ['Órgão 90001'])
        self.assertIsNone(data['payroll']['current'])
        self.assertContains(self.client.get(self.url), 'Sem registros com este código')

    def test_rows_show_the_code_and_missing_indicators_are_not_zero(self):
        self.load()
        response = self.client.get(self.url)
        self.assertContains(response, '33903900')
        self.assertContains(response, 'Sem registros neste ano')  # modalidade 91 inexistente nos dois anos
        self.assertNotContains(response, 'Não informado')
        self.assertContains(response, 'Registros coletados em')
        self.assertContains(response, 'Contagem conferida com a fonte em')

    def test_explains_every_month_left_out(self):
        publish(2025, 1, [('20101', '1.00', '', '')])
        for month in (1, 2, 3):
            publish(2026, month, [('20101', '1.00', '', '')])
        publish(2027, 1, [('20101', '1.00', '', '')], collected=local_moment(2027, 1, 20))
        self.assertEqual(self.client.get(self.url).context['limits'], [
            'Fevereiro e Março de 2026 ficam de fora porque 2025 só tem meses encerrados até Janeiro.',
            '2027 ainda não tem mês encerrado para comparar.',
        ])
        publish(2025, 2, [('20101', '1.00', '', '')])
        limits = self.client.get(self.url).context['limits']
        self.assertEqual(limits[0], 'Março de 2026 fica de fora porque 2025 só tem meses encerrados até Fevereiro.')

    def test_invalid_year_lists_the_available_ones(self):
        self.load()
        response = self.client.get(self.url, {'ano': '2024'})
        self.assertContains(response, 'Escolha um dos anos disponíveis para comparar: 2025.', status_code=400)

    def test_large_percent_uses_a_thousands_separator(self):
        self.assertEqual(change(Decimal('12380'), Decimal('1000'))['percent'], '1.138,0')

    def test_percent_is_omitted_without_a_positive_base(self):
        self.assertEqual(change(Decimal(10), Decimal(0))['percent'], '')
        self.assertEqual(change(Decimal(10), Decimal(-5))['percent'], '')
        self.assertEqual(change(Decimal(5), Decimal(5))['direction'], '')

    def test_reports_that_there_is_nothing_to_compare(self):
        publish(2026, 1, [('20101', '1.00', '', '')])
        response = self.client.get(self.url)
        self.assertContains(response, 'Comparação ainda não disponível')
        self.assertNotContains(self.client.get(reverse('pagamentos:index')), 'O estado pagou mais ou menos')

    def test_rejects_a_year_that_cannot_be_compared(self):
        self.load()
        for value in ('2026', '2024', 'abc'):
            with self.subTest(value=value):
                self.assertEqual(self.client.get(self.url, {'ano': value}).status_code, 400)
        self.assertContains(self.client.get(reverse('pagamentos:index')), f'{self.url}?ano=2025')

    def test_current_year_without_closed_month_keeps_the_last_comparable_pair(self):
        publish(2024, 1, [('20101', '1.00', '', '')])
        publish(2025, 1, [('20101', '2.00', '', '')])
        publish(2026, 1, [('20101', '3.00', '', '')], collected=local_moment(2026, 1, 20))
        response = self.client.get(self.url)
        self.assertEqual((response.context['year'], response.context['reference']), (2025, 2024))

    def test_month_closes_after_its_last_day_in_roraima(self):
        period = PaymentMonth(year=2026, month=1, fetched_at=datetime(2026, 2, 1, 3, tzinfo=UTC))
        self.assertFalse(period.is_closed)  # 31/01 às 23h em Boa Vista
        period.verified_at = datetime(2026, 2, 1, 5, tzinfo=UTC)
        self.assertTrue(period.is_closed)
