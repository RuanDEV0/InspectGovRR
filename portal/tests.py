import os
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from importlib import import_module
from itertools import product
from unittest.mock import patch

from django.templatetags.static import static
from django.apps import apps
from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from contratos.models import ContractSnapshot
from diarias.models import DailySnapshot
from pagamentos.models import PaymentMonth
from receita_arrecadada.models import RevenueSnapshot
from remuneracoes.models import PayrollSnapshot
from unidades.models import Unit

from .formatting import brl, brl_compact, mask_cpf, month_range
from .glossary import TERMS
from .modules import AVAILABLE, GROUPS, UPCOMING


class SecretKeyTests(SimpleTestCase):
    """As chaves publicadas nos arquivos de exemplo não servem em um ambiente real."""

    def start(self, key, debug):
        return subprocess.run(
            [sys.executable, '-c', 'import InspectGovRR.settings'], cwd=settings.BASE_DIR,
            env={**os.environ, 'DJANGO_SECRET_KEY': key, 'DJANGO_DEBUG': debug},
            capture_output=True, text=True, check=False,
        )

    def test_example_keys_are_refused_outside_debug(self):
        keys = [
            line.split('=', 1)[1] for name in ('.env.dev.example', '.env.prod.example')
            for line in (settings.BASE_DIR / name).read_text().splitlines()
            if line.startswith('DJANGO_SECRET_KEY=')
        ]
        self.assertEqual(len(keys), 2)
        for key in keys:
            with self.subTest(key=key):
                self.assertIn('arquivo de exemplo', self.start(key, 'False').stderr)
                self.assertEqual(self.start(key, 'True').returncode, 0)
        self.assertEqual(self.start('uma-chave-propria-e-aleatoria', 'False').returncode, 0)


class MaskStoredCpfTests(TestCase):
    def test_migration_masks_units_revenue_and_payroll_already_stored(self):
        Unit.objects.create(code='1', name='Fulano 12345678909')
        RevenueSnapshot.objects.create(
            fiscal_year=2026, month_start=1, month_end=2, rows=[{'unit_name': 'Fulano 12345678909', 'amount': '1.00'}],
        )
        PayrollSnapshot.objects.create(year=2026, month=1, rows=[{'id': '12345678909', 'name': '123.456.789-09'}])
        import_module('integrations.migrations.0011_mask_cpf').mask_stored_cpf(apps, None)
        self.assertEqual(Unit.objects.get().name, 'Fulano ***.456.789-**')
        self.assertEqual(RevenueSnapshot.objects.get().rows[0]['unit_name'], 'Fulano ***.456.789-**')
        self.assertEqual(PayrollSnapshot.objects.get().rows, [{'id': '12345678909', 'name': '***.456.789-**'}])

    def test_invalid_database_url_does_not_echo_the_password(self):
        result = subprocess.run(
            [sys.executable, '-c', 'import InspectGovRR.settings'], cwd=settings.BASE_DIR,
            env={**os.environ, 'DATABASE_URL': 'postgres://usuario:segredo/x@banco:5432/base'},
            capture_output=True, text=True, check=False,
        )
        self.assertIn('DATABASE_URL inválida', result.stderr)
        self.assertNotIn('segredo', result.stderr)


class FormattingTests(SimpleTestCase):
    def test_cpf_shows_only_the_six_middle_digits(self):
        for raw in ('123.456.789-09', '123.456.789-00', '123456789-00', '12345678909'):
            self.assertEqual(mask_cpf(f'Fulano {raw}.'), 'Fulano ***.456.789-**.', raw)
        self.assertEqual(mask_cpf('12345678909,123.456.789-09'), '***.456.789-**,***.456.789-**')

    def test_cpf_with_other_punctuation_is_masked(self):
        for raw in (
            '123.456.789/09', '123456789/09', '123.456.789–09', '123.456.789‑09', '123.456.789 - 09',
            '123.456.789.09', '123456.78909', '123.45678909',
        ):
            self.assertEqual(mask_cpf(f'Fulano {raw}'), 'Fulano ***.456.789-**', raw)
        self.assertEqual(mask_cpf('123.456.789-09,5 diária'), '***.456.789-**,5 diária')

    def test_any_punctuation_is_handled_without_error(self):
        separators = ('', '.', '-', '/', ' - ', ' ', ',')
        for first, second, third in product(separators, repeat=3):
            mask_cpf(f'123{first}456{second}789{third}09')

    def test_other_numbers_are_not_mistaken_for_cpf(self):
        for text in (
            '', '22101000123/2026', '12345678901', '12345678909.00', 'R$ 123.456.789,09',
            '12.345.678/0001-95', '123456789012', '999999.99999', '123456789.01', '123456789 - 01',
            '17101.000001/2026.01',
        ):
            self.assertEqual(mask_cpf(text), text)

    def test_currency_uses_brazilian_separators(self):
        self.assertEqual(brl('1400000.5'), 'R$ 1.400.000,50')
        self.assertEqual(brl(None), 'Não informado')

    def test_compact_currency_reads_like_speech(self):
        self.assertEqual(brl_compact(Decimal('11980329920.70')), 'R$ 11,98 bilhões')
        self.assertEqual(brl_compact('1266751775.39'), 'R$ 1,27 bilhão')
        self.assertEqual(brl_compact('1400000'), 'R$ 1,4 milhão')
        self.assertEqual(brl_compact('199287.24'), 'R$ 199,29 mil')
        self.assertEqual(brl_compact('950'), 'R$ 950,00')

    def test_month_range(self):
        self.assertEqual(month_range(2026, 1, 10), 'Janeiro a Outubro de 2026')
        self.assertEqual(month_range(2026, 8, 8), 'Agosto de 2026')


class PortalPagesTests(TestCase):
    def test_health_check_confirms_database_connection(self):
        response = self.client.get(reverse('healthz'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'ok')

    def test_health_check_reports_database_failure(self):
        with patch('portal.views.connection.cursor', side_effect=OSError('database unavailable')):
            response = self.client.get(reverse('healthz'))
        self.assertEqual(response.status_code, 503)

    def test_home_lists_available_and_upcoming_themes(self):
        response = self.client.get(reverse('home'))
        for module in AVAILABLE:
            self.assertContains(response, module.question)
            self.assertContains(response, module.nav_label)
            self.assertContains(response, reverse(module.url_name))
        self.assertContains(response, 'Em breve:')
        self.assertContains(response, 'restos a pagar')
        for group in GROUPS:
            self.assertContains(response, f'id="{group.key}"')
        self.assertContains(response, 'Ainda sem dados importados')
        self.assertNotContains(response, '/integrations/')

    def test_every_module_belongs_to_a_group(self):
        keys = {group.key for group in GROUPS}
        self.assertTrue(all(module.group in keys for module in (*AVAILABLE, *UPCOMING)))

    def test_header_groups_themes_in_one_menu(self):
        response = self.client.get(reverse('unidades:list'))
        self.assertContains(response, 'data-nav-themes')
        self.assertContains(response, 'class="site-nav__current">Órgãos<')
        for module in AVAILABLE:
            self.assertContains(response, module.question)

    def test_home_highlights_come_from_imported_data(self):
        self.assertNotContains(self.client.get(reverse('home')), 'Maior arrecadação')
        RevenueSnapshot.objects.create(
            fiscal_year=2026, month_start=1, month_end=10,
            rows=[{'unit_code': '1', 'unit_name': 'Tesouro do Estado', 'amount': '11980329920.70'}],
        )
        response = self.client.get(reverse('home'))
        self.assertContains(response, 'Maior arrecadação · Janeiro a Outubro de 2026 · Tesouro do Estado')
        self.assertContains(response, 'R$ 11,98 bilhões')

    def test_home_marks_a_month_collected_before_it_ended(self):
        collected = datetime(2026, 1, 17, 15, tzinfo=UTC)
        PaymentMonth.objects.create(year=2026, month=1, total=Decimal('10'), record_count=1, fetched_at=collected)
        self.assertContains(self.client.get(reverse('home')), 'Janeiro de 2026 · janeiro parcial')

    def test_home_survives_an_incomplete_contract_summary(self):
        ContractSnapshot.objects.create(fiscal_year=2026, summary={'contracted': '1.00'})
        self.assertEqual(self.client.get(reverse('home')).status_code, 200)

    def test_home_shows_the_total_paid_in_travel_allowances(self):
        DailySnapshot.objects.create(year=2026, summary={'paid': '1010649.48'}, source_count=1)
        rows = [row for group in self.client.get(reverse('home')).context['groups'] for row in group['rows']]
        daily = next(row for row in rows if row['short_title'] == 'Diárias')
        self.assertEqual((daily['subtitle'], daily['value']), ('Total pago em diárias · 2026 · soma do portal', 'R$ 1,01 milhão'))

    def test_every_page_shows_data_source_notice_and_favicon(self):
        for url in (reverse('home'), reverse('glossary'), reverse('unidades:list')):
            response = self.client.get(url)
            self.assertContains(response, 'data-source-dialog')
            self.assertContains(response, 'swagger-ui')
            self.assertContains(response, static('favicon.ico'))
            self.assertNotContains(response, 'logo-republica')
            self.assertNotContains(response, 'sem alterações')

    def test_header_source_button_opens_the_notice_and_still_links_to_the_api(self):
        response = self.client.get(reverse('unidades:list'))
        self.assertContains(response, 'rel="noopener noreferrer" data-source-open>')
        self.assertNotContains(response, 'ui-seal')

    def test_each_term_has_its_own_address(self):
        response = self.client.get(reverse('glossary'))
        for slug in ('empenho', 'aditivo', 'api_transparencia'):
            self.assertContains(response, f'<li id="{slug}">')

    def test_glossary_groups_terms_and_links_back_to_the_theme(self):
        response = self.client.get(reverse('glossary'))
        groups = {group['key']: group for group in response.context['groups']}
        self.assertEqual(len(groups), 5)
        self.assertEqual(sum(len(group['terms']) for group in groups.values()), len(TERMS))
        self.assertContains(response, 'Ver em Contratos')
        self.assertContains(response, 'href="#grupo-recebe"')

    def test_agencies_without_data_show_the_catalog_message_and_no_index(self):
        response = self.client.get(reverse('unidades:list'))
        self.assertContains(response, 'Ainda não há dados importados para este período.')
        self.assertNotContains(response, 'ui-page-nav')

    @override_settings(DEBUG=False)
    def test_unknown_page_has_plain_language_and_reference_code(self):
        response = self.client.get('/pagina-que-nao-existe/')
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, 'Não encontramos esta página ou registro.', status_code=404)
        self.assertContains(response, 'NAVEGACAO-404', status_code=404)
        self.assertContains(response, reverse('home'), status_code=404)

    @override_settings(DEBUG=False)
    def test_unexpected_error_hides_exception_details(self):
        self.client.raise_request_exception = False
        with patch('portal.views._highlights', side_effect=RuntimeError('segredo-teste')):
            response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 500)
        self.assertContains(response, 'Não foi possível abrir esta página agora.', status_code=500)
        self.assertContains(response, 'SISTEMA-500', status_code=500)
        self.assertNotContains(response, 'segredo-teste', status_code=500)

    def test_module_pages_show_official_term(self):
        Unit.objects.create(code='1', name='Secretaria de Estado da Saúde', acronym='SESAU')
        response = self.client.get(reverse('unidades:list'))
        self.assertContains(response, '<summary>Nome na fonte</summary>')
        self.assertContains(response, '<p>Unidades orçamentárias</p>')
        self.assertContains(response, 'aria-current="page"')
