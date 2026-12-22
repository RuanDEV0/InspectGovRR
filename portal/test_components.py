"""Componentes compartilhados e o esqueleto das páginas de tema (templates/module.html)."""

from decimal import Decimal

from django.template import Context, Template
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse

from .glossary import GLOSSARY_GROUPS, TERMS, terms
from .modules import AVAILABLE

PAGE = """{% extends 'module.html' %}{% load portal %}
{% block body %}<section id="resumo">Corpo da página</section>{% endblock %}
{% block how %}<details class="ui-how__item"><summary>Limites destes dados</summary></details>{% endblock %}"""


def render(source, **context):
    return Template('{% load portal %}' + source).render(Context(context))


class ModuleSkeletonTests(SimpleTestCase):
    def page(self, **context):
        module = next(item for item in AVAILABLE if item.url_name == 'pagamentos:index')
        request = RequestFactory().get('/pagamentos/')
        base = {'current_module': module, 'request': request}
        return Template(PAGE).render(Context({**base, **context}))

    def test_blocks_come_in_the_reading_order(self):
        html = self.page(
            read='Só o que já foi pago.', nav=[('Resumo', 'resumo'), ('Como ler', 'como-ler')],
            glossary=terms('empenho', 'credor'), period='Janeiro de 2026',
            how={'source_name': 'Pagamento', 'verified_at': '02/01/2026'},
        )
        marks = [
            '<h1>Para onde foi o dinheiro público?</h1>', 'aria-label="Nesta página"', 'Só o que já foi pago.',
            'Corpo da página', 'id="como-ler"', 'Limites destes dados', 'Nome na fonte', 'Termos desta página',
        ]
        positions = [html.index(mark) for mark in marks]
        self.assertEqual(positions, sorted(positions))
        self.assertIn('href="#como-ler">Como ler</a>', html)
        self.assertIn('href="/entenda/#empenho">Empenho</a>', html)
        self.assertEqual(html.count('<h1'), 1)
        self.assertNotIn('Nome oficial', html)

    def test_page_without_data_has_no_index_reading_strip_or_terms(self):
        html = self.page()
        self.assertIn('Corpo da página', html)
        for mark in ('ui-page-nav', 'ui-read', 'como-ler', 'ui-terms'):
            self.assertNotIn(mark, html)

    def test_reading_strip_does_not_link_to_a_missing_section(self):
        html = self.page(read='Aviso.')
        self.assertIn('Aviso.', html)
        self.assertNotIn('#como-ler', html)


class ComponentTests(SimpleTestCase):
    def test_term_tag_links_to_the_explanation_and_escapes_the_label(self):
        self.assertEqual(render("{% term 'empenho' %}"), '<a class="ui-term" href="/entenda/#empenho">Empenho</a>')
        self.assertIn('>&lt;b&gt;</a>', render("{% term 'empenho' label %}", label='<b>'))

    def test_every_term_has_an_address_and_a_group(self):
        groups = {key for key, _ in GLOSSARY_GROUPS}
        for slug, item in TERMS.items():
            with self.subTest(slug=slug):
                self.assertEqual(item.slug, slug)
                self.assertIn(item.group, groups)
                if item.module:
                    reverse(item.module)

    def test_scope_is_a_get_form_with_the_fields_and_the_active_choices(self):
        html = render(
            '{% scope chips=chips clear_url="?ano=2026" %}<input name="mes" value="{{ value }}">{% endscope %}',
            chips=[{'label': '2026'}, {'label': 'Saúde', 'url': '?ano=2026'}], value='"><script>',
        )
        self.assertIn('method="get"', html)
        self.assertIn('<input name="mes" value="&quot;&gt;&lt;script&gt;">', html)
        self.assertIn('<span>2026</span>', html)
        self.assertIn('<a href="?ano=2026">Saúde', html)
        self.assertIn('Limpar recorte', html)
        self.assertEqual(html.count('type="submit"'), 1)
        self.assertNotIn(' open', html)

    def test_scope_without_choices_shows_only_the_form(self):
        html = render('{% scope expanded=True %}{% endscope %}')
        self.assertNotIn('ui-scope__chips', html)
        self.assertIn(' open>', html)

    def test_bar_and_stack_widths_use_a_decimal_point(self):
        bar = render_to_string('components/ui/bar.html', {'width': Decimal('12.5')})
        self.assertIn('width: 12.5%', bar)
        stack = render_to_string('components/ui/stack.html', {
            'parts': [{'width': Decimal('65.1')}, {'width': '34.9'}], 'label': 'Divisão',
        })
        self.assertIn('width: 65.1%', stack)
        self.assertIn('width: 34.9%', stack)
        self.assertIn('aria-label="Divisão"', stack)

    def test_row_is_one_link_when_it_has_an_address(self):
        row = render_to_string('components/ui/row.html', {
            'href': '?orgao=1', 'position': 1, 'title': 'Saúde', 'value': 'R$ 1,00', 'width': '0',
        })
        self.assertEqual(row.count('<a '), 1)
        self.assertIn('Posição 1', row)
        self.assertIn('width: 0%', row)
        plain = render_to_string('components/ui/row.html', {'title': 'Saúde', 'value': 'não informado'})
        self.assertNotIn('<a ', plain)
        self.assertNotIn('ui-bar', plain)

    def test_figures_keep_zero_and_missing_apart(self):
        html = render_to_string('components/ui/figures.html', {'items': [
            {'label': 'Total', 'value': Decimal(0), 'kind': 'money'},
            {'label': 'Folha', 'value': None, 'kind': 'compact'},
            {'label': 'Registros', 'value': 92281, 'kind': 'count'},
        ]})
        self.assertIn('R$ 0,00', html)
        self.assertIn('Não informado', html)
        self.assertIn('92.281', html)
        self.assertEqual(html.count('ui-figures__main'), 1)

    def test_trail_marks_the_current_step(self):
        html = render_to_string('components/ui/trail.html', {'steps': [
            {'label': 'Todos', 'url': '?ano=2026'}, {'label': 'Saúde', 'current': True},
        ]})
        self.assertIn('<a href="?ano=2026">Todos</a>', html)
        self.assertIn('<span aria-current="page">Saúde</span>', html)
