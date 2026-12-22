"""As regras de docs/ que uma máquina consegue conferir, aplicadas ao repositório inteiro."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from django.urls import URLPattern, get_resolver

from tools import check_rules

TRY = 'try:\n    x()\nexcept ValueError as exc:\n    '
COLLECTS = 'from a.services import sync_a\n\n\n'
HANDLE = 'class Command(BaseCommand):\n    def handle(self, *args, **options):\n        '

# Para cada regra: trechos que ela precisa recusar e trechos parecidos que são válidos.
SAMPLES = {
    'SINTAXE': ([('contratos/services.py', 'def x(:\n')], [('contratos/services.py', 'x = 1\n')]),
    'CAMADA-1': (
        [
            ('contratos/views.py', 'from integrations.fiplan_api.client import FiplanClient\n'),
            ('contratos/mappers.py', 'from integrations import fiplan_api\n'),
            ('contratos/services.py', 'import requests\n'),
            ('contratos/views.py', 'def index(request):\n    services.sync_contracts()\n'),
            ('contratos/views.py', 'call_command("sync_contracts")\n'),
            ('portal/templatetags/portal.py', 'def x():\n    from urllib import request\n'),
        ],
        [
            ('contratos/services.py', 'from integrations.fiplan_api.client import FiplanClient\n'),
            ('contratos/services.py', 'sync_contracts()\n'),
            ('integrations/fiplan_api/client.py', 'import httpx\n'),
            ('tools/medir.py', 'import httpx\n'),
            ('contratos/views.py', 'from urllib.parse import urlencode\n'),
        ],
    ),
    'CAMADA-2': (
        [
            ('api/views.py', 'from pagamentos.views import x\n'), ('pagamentos/services.py', 'from .views import x\n'),
            ('pagamentos/services.py', 'from . import views\n'), ('pagamentos/services.py', 'import portal.views\n'),
        ],
        [('api/urls.py', 'from . import views\n'), ('api/views.py', 'from django.views.decorators.http import x\n')],
    ),
    'SEGREDO-1': (
        [
            ('a/services.py', 'try:\n    x()\nexcept ValueError as exc:\n    logger.error("falhou: %s", exc)\n'),
            ('a/services.py', 'try:\n    x()\nexcept ValueError as exc:\n    logger.error(f"falhou: {exc}")\n'),
            ('a/services.py', 'try:\n    x()\nexcept ValueError as exc:\n    raise CommandError(str(exc))\n'),
            ('a/services.py', TRY + 'msg = str(exc)\n    logger.error(msg)\n'),
            ('a/services.py', TRY + 'job.error_message = f"{exc}"\n'),
            ('a/services.py', TRY + 'raise RuntimeError(str(exc))\n'),
            ('a/services.py', TRY + 'logging.getLogger(__name__).error("%s", exc)\n'),
            ('a/services.py', TRY + 'LOGGER.error("%s", exc.request.url)\n'),
            ('a/views.py', TRY + 'return HttpResponse(str(exc))\n'),
            ('a/services.py', 'logger.exception("falhou")\n'), ('a/services.py', 'logger.error("x", exc_info=True)\n'),
            ('a/services.py', 'traceback.print_exc()\n'),
        ],
        [
            ('a/services.py', 'try:\n    x()\nexcept ValueError as exc:\n    logger.error("%s", type(exc).__name__)\n'),
            ('a/services.py', TRY + 'raise ValueError("ruim") from exc\n'),
            ('a/services.py', TRY + 'logger.error("%s", exc.response.status_code)\n'),
            ('a/services.py', TRY + 'if exc.response.status_code != 401:\n        raise\n'),
        ],
    ),
    'SEGREDO-2': (
        [
            ('a/management/commands/sync.py', COLLECTS + HANDLE + body) for body in (
                'sync_a()\n',
                'try:\n            sync_a()\n        finally:\n            x()\n',
                'try:\n            sync_a()\n        except AError:\n            x()\n',
                'try:\n            sync_a()\n        except Exception:\n            raise\n',
            )
        ],
        [
            ('a/management/commands/sync.py', COLLECTS + HANDLE
             + 'try:\n            sync_a()\n        except Exception:\n            raise CommandError("x") from None\n'),
            ('a/management/commands/contar.py', HANDLE + 'self.stdout.write("1")\n'),
        ],
    ),
    'HTML-1': (
        [
            ('a/templates/a.html', '{{ reason|safe }}'), ('a/templates/a.html', '{{ x | safe }}'),
            ('a/templates/a.html', '{% autoescape off %}'),
            ('a/templates/a.html', '{% filter safe %}'), ('a/static/a/a.js', 'panel.innerHTML = name;'), ('a/templatetags/a.py', 'mark_safe(value)\n'),
            ('a/templatetags/a.py', 'format_html(f"<b>{value}</b>")\n'),
        ],
        [('a/templates/a.html', '{{ reason }} safe'), ('a/templates/a.html', '{# não use |safe #}'),
         ('a/static/a/a.js', 'panel.textContent = name;'), ('a/templatetags/a.py', 'format_html("<b>{}</b>", value)\n')],
    ),
    'DINHEIRO-1': (
        [('a/mappers.py', 'total = float(value)\n'), ('a/models.py', 'x = models.FloatField()\n'),
         ('a/mappers.py', 'total = Decimal(0.1)\n'), ('a/mappers.py', 'sum(map(float, values))\n')],
        [('a/mappers.py', 'total = Decimal(value)\n'), ('a/mappers.py', 'timeout = float(3)\n')],
    ),
    'CPF-2': (
        [('a/mappers.py', 'def normalize(item):\n    return item\n')],
        [('a/mappers.py', 'from portal.formatting import mask_cpf\n'), ('a/services.py', 'x = 1\n')],
    ),
    'CPF-1': (
        [('a/models.py', 'class A(models.Model):\n    recipient_cpf = models.CharField()\n'),
         ('a/models/b.py', 'class A(models.Model):\n    cpf: str = models.CharField()\n')],
        [('a/models.py', 'class A(models.Model):\n    person_id = models.CharField()\n')],
    ),
    'ADMIN-1': (
        [
            ('a/admin.py', 'class A(admin.ModelAdmin):\n    pass\n'), ('a/admin.py', 'admin.site.register(A)\n'),
        ],
        [('a/admin.py', 'class A(ImportedRecordAdmin):\n    pass\n')],
    ),
    'MENSAGEM-1': (
        [
            ('a/views.py', 'INVALID_YEAR = "Ano inválido"\n'), ('a/views.py', 'context["error"] = "Ano inválido"\n'),
            ('a/views.py', 'context = {"error": "Ano inválido"}\n'), ('a/views.py', 'ERRO_ANO = "Ano inválido"\n'),
            ('a/views.py', 'context.update(error="Ano inválido")\n'),
            ('a/views.py', 'HttpResponseBadRequest("Ano inválido")\n'),
        ],
        [('a/views.py', 'context = {"error": PUBLIC_ERRORS["ENTRADA-001"]}\n'), ('a/views.py', 'context["error"] = ""\n'),
         ('a/views.py', 'counts = {"error": f"{n}"}\n')],
    ),
    'REUSO-1': (
        [('a/mappers.py', 'def money(value):\n    pass\n'), ('a/mappers.py', 'def _money(value):\n    pass\n'),
         ('a/mappers.py', 'money = lambda value: value\n'), ('a/views.py', 'def brl(value):\n    pass\n')],
        [('a/mappers.py', 'def money_rows(value):\n    pass\n'), ('portal/formatting.py', 'def brl(value):\n    pass\n')],
    ),
    'ESTILO-1': (
        [
            ('a/static/a/index.css', '.a { color: #12734f; }'), ('a/static/a/index.css', '    color: #fff;'),
            ('a/static/a/index.css', '.a { color: #123456; } .b { margin: 0; }'),
            ('a/static/a/index.css', '.a { box-shadow: 0 1px rgba(0, 0, 0, .2); }'),
            ('a/templates/a.html', '<p style="color: #123456">'),
        ],
        [
            ('a/static/a/index.css', '.a { color: var(--color-brand); }'), ('a/static/a/index.css', '#abc:hover,\n#face { margin: 0; }'),
            ('a/static/a/index.css', '/* issue #123 */ .a { fill: url(#abc); }'),
            ('a/templates/a.html', '<i style="width: 3%"></i><a href="#abc">'),
            ('static/css/tokens.css', '--color-brand: #12734f;'),
        ],
    ),
    'DEP-1': (
        [
            ('requirements.txt', 'Django>=6.0\n'), ('requirements-dev.txt', 'ruff\n'),
            ('requirements.txt', 'Django==6.*\n'),
        ],
        [('requirements-dev.txt', '# nota\n-r requirements.txt\npsycopg[binary]==3.3.6\n')],
    ),
    'UI-2': (
        [('a/templates/a.html', '<i style="width: 3%"></i>'), ('templates/components/ui/row.html', "<i style='margin:0'>"),
         ('a/templates/a.html', '<i {% if w %}style="x"{% endif %}>'), ('a/templates/a.html', '<i STYLE="x">'),
         ('a/templates/a.html', '<style>.a{ margin: 0; }</style>')],
        [('templates/components/ui/bar.html', '<i style="width: 3%">'), ('a/templates/a.html', '<i class="x-style="></i>'),
         ('a/templates/a.html', '{% comment %}<i style="x">{% endcomment %}')],
    ),
    'UI-3': (
        [('a/templates/a.html', "{% include 'components/ui/amount.html' with value=x %}"),
         ('a/templates/a.html', '{% include "components/ui/amount.html" %}'),
         ('a/templates/a.html', "{% include 'components/ui/amount.html' with title='50% do total' %}"),
         ('a/templates/a.html', "{% include 'components/ui/amount.html' with value='ver only agora' %}")],
        [('a/templates/a.html', "{% include 'components/ui/amount.html' with value=x only %}"),
         ('a/templates/a.html', "{% include 'components/ui/amount.html' with title='50% do total' only %}"),
         ('a/templates/a.html', "{% include 'a/_row.html' %}")],
    ),
    'UI-4': (
        [('a/static/a/index.css', '.a .ui-card{ margin: 0; }'), ('static/css/pages/b.css', '@media (max-width: 760px){ .ui-badge{ margin: 0; } }'),
         ('a/static/a/index.css', '.a [class*="ui-card"]{ margin: 0; }')],
        [('static/css/components/ui.css', '.ui-card{ margin: 0; }'), ('a/static/a/index.css', '/* .ui-card */ .a-ui-card{ margin: 0; }')],
    ),
    'UI-5': (
        [('a/templates/a.html', '<h1>Título</h1>'), ('a/templates/a.html', '<h1 class="x">'), ('a/templates/a.html', '<H1>')],
        [('templates/components/ui/page-hero.html', '<h1>{{ title }}</h1>'), ('a/templates/a.html', '<h2>Título</h2>')],
    ),
    'UI-6': (
        [('a/templates/a.html', '<script>x()</script>'), ('a/templates/a.html', '<script type="module">'),
         ('a/templates/a.html', '<script data-src="x">x()</script>'), ('a/templates/a.html', '<SCRIPT>x()</SCRIPT>')],
        [('a/templates/a.html', '<script src="{% static \'a.js\' %}" defer></script>'), ('templates/default.html', '<script>x()</script>'),
         ('a/templates/a.html', '<script\n    src="a.js" defer></script>')],
    ),
    'UI-7': (
        [('a/static/a/index.css', '@media (max-width: 900px){ .a{ margin: 0; } }'),
         ('static/css/components/b.css', '@media (min-width: 1021px){ .a{ margin: 0; } }'),
         ('a/static/a/index.css', '@media screen and (width > 40em){ .a{ margin: 0; } }'),
         ('a/static/a/index.css', '@media (760px < width < 900px){ .a{ margin: 0; } }'),
         ('a/static/a/index.css', '@media (480px <= width <= 900px){ .a{ margin: 0; } }'),
         ('a/static/a/index.css', '@media (max-width: calc(900px)){ .a{ margin: 0; } }')],
        [('a/static/a/index.css', '@media (max-width: 760px){ .a{ max-width: 900px; } }'),
         ('a/static/a/index.css', '@media (width > 1020px){ .a{ margin: 0; } }'),
         ('a/static/a/index.css', '@media (480px < width <= 760px){ .a{ margin: 0; } }'),
         ('a/static/a/index.css', '@media (max-width: 760px) and (max-height: 500px){ .a{ margin: 0; } }'),
         ('a/static/a/index.css', '@media (prefers-reduced-motion: reduce){ .a{ margin: 0; } }')],
    ),
}


class ProjectRulesTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.findings = check_rules.check_repository()

    def test_repository_has_no_new_violation(self):
        problems = check_rules.over_limit(self.findings)
        self.assertEqual(problems, [], '\n' + '\n'.join(map(str, problems)))

    def test_accepted_debt_only_shrinks(self):
        self.assertEqual(check_rules.stale_exceptions(self.findings), [])
        for key, (_, reason) in check_rules.EXCEPTIONS.items():
            self.assertRegex(reason, r'^([A-Z]\d+[.:]|Decisão: )', f'{key} precisa citar o achado ou a decisão')

    def test_each_rule_refuses_the_mistake_and_accepts_the_right_form(self):
        # ENV-1 e UI-1 comparam arquivos entre si e têm teste próprio.
        self.assertEqual(set(SAMPLES), set(check_rules.RULES) - {'ENV-1', 'UI-1'})
        for rule, (refused, accepted) in SAMPLES.items():
            for path, text in refused:
                with self.subTest(rule=rule, refused=text):
                    self.assertIn(rule, [item.rule for item in check_rules.check_text(path, text)])
            for path, text in accepted:
                with self.subTest(rule=rule, accepted=text):
                    self.assertNotIn(rule, [item.rule for item in check_rules.check_text(path, text)])

    def test_every_ui_class_used_in_a_template_has_style(self):
        root = check_rules.ROOT
        styled = {'ui-scope'}  # só agrupa; o estilo está nos elementos ui-scope__*.
        for path in (root / 'static' / 'css').rglob('*.css'):
            styled.update(re.findall(r'\.(ui-[\w-]+)', path.read_text(encoding='utf-8')))
        missing = {}
        for path in root.rglob('templates/**/*.html'):
            relative = path.relative_to(root)
            if '.venv' in relative.parts:
                continue
            for value in re.findall(r'class="([^"]*)"', path.read_text(encoding='utf-8')):
                for name in re.findall(r'(?<![\w-])ui-[\w-]+', value):
                    # "ui-badge--{{ tom }}" completa o nome na renderização.
                    if not name.endswith('-') and name not in styled:
                        missing[name] = relative.as_posix()
        self.assertEqual(missing, {}, 'Classe usada em template sem regra em static/css/.')

    def test_components_must_be_in_the_catalogue(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            components = root / 'templates' / 'components' / 'ui'
            components.mkdir(parents=True)
            (root / 'docs').mkdir()
            (root / 'docs' / 'design-system.md').write_text('| `bar.html` | barra |\n| `glossary-section.html` |')
            for name in ('bar.html', 'section.html', 'novo.html'):
                (components / name).write_text('')
            found = check_rules.uncatalogued_components(root)
        # Um nome que é só o fim de outro não vale como entrada.
        self.assertEqual([(item.path, item.rule) for item in found], [
            ('templates/components/ui/novo.html', 'UI-1'), ('templates/components/ui/section.html', 'UI-1'),
        ])

    def test_environment_variables_must_be_in_the_readme(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for path, text in (
                ('README.md', 'DJANGO_DEBUG'), ('InspectGovRR/settings.py', "env('DJANGO_DEBUG')\nenv('DJANGO_DEB')\nos.getenv('SENTRY_DSN')\n"),
                ('integrations/jobs.py', "flag('FIPLAN_NOVA')\n"),
            ):
                (root / path).parent.mkdir(exist_ok=True)
                (root / path).write_text(text)
            found = check_rules.undocumented_variables(root)
        self.assertEqual([(item.path, item.line) for item in found],
                         [('InspectGovRR/settings.py', 2), ('InspectGovRR/settings.py', 3), ('integrations/jobs.py', 1)])


class AssistantHookTests(SimpleTestCase):
    script = Path(check_rules.ROOT) / 'tools' / 'claude_hook.py'

    def run_hook(self, root, path):
        return subprocess.run(  # noqa: S603 - executa o próprio script do projeto
            [sys.executable, str(self.script)], input=json.dumps({'tool_input': {'file_path': str(path)}}),
            env={**os.environ, 'CLAUDE_PROJECT_DIR': str(root)}, capture_output=True, text=True, check=False,
        )

    def test_returns_the_violation_and_stays_silent_when_the_file_is_fine(self):
        with TemporaryDirectory() as folder, TemporaryDirectory() as outside:
            bad, good = Path(folder) / 'ruim.html', Path(folder) / 'bom.html'
            bad.write_text('{{ reason|safe }}')
            good.write_text('{{ reason }}')
            foreign = Path(outside) / 'fora.html'
            foreign.write_text('{{ reason|safe }}')
            result = self.run_hook(folder, bad)
            self.assertEqual(result.returncode, 2)
            self.assertIn('ruim.html:1 [HTML-1]', result.stderr)
            for path in (good, foreign, Path(folder) / 'apagado.html'):
                with self.subTest(path=path.name):
                    result = self.run_hook(folder, path)
                    self.assertEqual((result.returncode, result.stdout, result.stderr), (0, '', ''))

    def test_strange_input_does_not_break_the_hook(self):
        with TemporaryDirectory() as folder:
            latin = Path(folder) / 'latin um.py'
            latin.write_bytes('# coleção\n'.encode('latin-1') + b'total = float(value)\n')
            result = self.run_hook(folder, latin)
            self.assertEqual(result.returncode, 2)
            self.assertIn('DINHEIRO-1', result.stderr)
        for event in ('', 'null', '[]', '{"tool_input": null}', '{"tool_input": {"file_path": 1}}'):
            with self.subTest(event=event):
                result = subprocess.run(  # noqa: S603 - executa o próprio script do projeto
                    [sys.executable, str(self.script)], input=event, capture_output=True, text=True, check=False,
                )
                self.assertEqual((result.returncode, result.stderr), (0, ''))

    def test_settings_point_to_the_hook(self):
        settings = json.loads((Path(check_rules.ROOT) / '.claude' / 'settings.json').read_text())
        entry = settings['hooks']['PostToolUse'][0]
        self.assertEqual(entry['matcher'], 'Edit|Write')
        self.assertIn('tools/claude_hook.py', entry['hooks'][0]['command'])


class PublicPagesStayLocalTests(TestCase):
    """Abrir uma página não pode consultar a fonte. Rotas novas sem parâmetros entram aqui sozinhas.

    O banco está vazio: só cobre o caminho sem dados. A chamada de coleta em views.py é barrada por CAMADA-1.
    """

    def routes(self, patterns=None, prefix='/'):
        for item in get_resolver().url_patterns if patterns is None else patterns:
            route = str(item.pattern).replace('^', '').replace('/?$', '/').replace('$', '')
            if prefix == '/' and route.startswith('admin'):
                continue
            if isinstance(item, URLPattern):
                if '<' not in route and '(' not in route:
                    yield prefix + route
            else:
                yield from self.routes(item.url_patterns, prefix + route)

    def test_public_routes_never_open_an_http_client(self):
        routes = list(self.routes())
        self.assertIn('/pagamentos/', routes)
        self.assertIn('/api/v1/pagamentos/resumo/', routes)
        with patch('httpx.Client.__init__', side_effect=AssertionError('a página consultou a fonte')):
            for route in routes:
                with self.subTest(route=route):
                    self.assertLess(self.client.get(route).status_code, 500)
