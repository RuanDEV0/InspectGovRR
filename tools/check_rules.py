"""Verifica as regras de docs/ que podem ser conferidas lendo o código.

Usa só a biblioteca padrão: roda no hook do assistente (um arquivo por edição), na suíte
(`portal/test_architecture.py`, o repositório inteiro) e à mão: `python -m tools.check_rules`.
"""

import ast
import re
import sys
from collections import Counter
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
SKIPPED_DIRS = {
    '.git', '.venv', 'venv', 'env', '__pycache__', '.idea', '.ruff_cache', 'var', 'staticfiles',
    'staticfiles_produção', 'node_modules',
}

CHECKED_SUFFIXES = {'.py', '.html', '.css', '.js', '.txt'}

# Código da regra -> como corrigir. O texto é o que o assistente lê quando erra.
RULES = {
    'SINTAXE': 'O arquivo não é Python válido.',
    'CAMADA-1': (
        'Só services.py, management/commands/ e integrations/ usam o cliente da fonte, e só integrations/fiplan_api/ '
        'faz HTTP. Views leem o banco e não chamam coletas (docs/engenharia-e-operacao.md, "Arquitetura e estrutura").'
    ),
    'CAMADA-2': (
        'Só urls.py importa views. Leve a consulta ou regra compartilhada para services.py ou selectors.py do app.'
    ),
    'SEGREDO-1': (
        'Use só type(exc).__name__ em log, comando, banco ou resposta: o texto da exceção pode trazer URL '
        'com CPF ou dado de conexão (docs/dados-e-privacidade.md).'
    ),
    'SEGREDO-2': (
        'handle() de coleta precisa de "except Exception" que mostre a falha com CommandError, type(exc).__name__ e "from None"; '
        'sem isso, o traceback imprime a URL da fonte. Modelo: sync_revenue.py.'
    ),
    'HTML-1': (
        'Não desligue o escape do Django (safe, autoescape off, mark_safe, format_html com texto montado) nem monte '
        'HTML em JavaScript (innerHTML); use textContent.'
    ),
    'DINHEIRO-1': 'Use Decimal e DecimalField; float perde centavos (docs/engenharia-e-operacao.md, "Padrão de código").',
    'CPF-1': 'CPF não é persistido em modelo; use o identificador HMAC (docs/dados-e-privacidade.md).',
    'CPF-2': 'Texto livre da fonte pode trazer CPF: passe-o por portal.formatting.mask_cpf no mapper.',
    'ADMIN-1': 'Dado importado é somente leitura no admin: herde de portal.admin_utils.ImportedRecordAdmin.',
    'MENSAGEM-1': 'Mensagem pública de erro fica em portal/errors.py (PUBLIC_ERRORS); a view só usa o código.',
    'REUSO-1': 'Essa função já existe. Importe a existente; se ela estiver em outro app, mova-a para portal/ antes.',
    'ESTILO-1': 'Cor nova vai para static/css/tokens.css; aqui, use var(--...) (docs/design-system.md).',
    'DEP-1': 'Fixe a versão exata com == (docs/engenharia-e-operacao.md, "Dependências").',
    'ENV-1': 'Variável de ambiente lida no código precisa estar documentada na tabela do README.md.',
    'UI-1': 'Componente em templates/components/ui/ precisa de uma entrada no catálogo de docs/design-system.md.',
    'UI-2': 'style= só em bar.html e stack.html. Use uma classe; para barras, os componentes (docs/design-system.md).',
    'UI-3': "include de components/ui/ leva 'only', para o componente receber só o que foi passado.",
    'UI-4': 'Classe ui-* é do componente: estilize em static/css/components/, não no CSS de uma página.',
    'UI-5': 'O h1 vem de page-hero.html: cada página tem um só, com a pergunta que ela responde.',
    'UI-6': 'Script vai em arquivo estático (static/js/ ou o app); o template não leva código.',
    'UI-7': 'Use as larguras de quebra 480, 760 ou 1020 px (static/css/tokens.css).',
}

# Componentes que calculam largura e, por isso, são os únicos com style=.
STYLE_COMPONENTS = ('templates/components/ui/bar.html', 'templates/components/ui/stack.html')
BREAKPOINTS = {'480', '760', '1020'}
# Condição de @media sobre largura, e cada medida escrita nela (também em intervalo ou calc()).
MEDIA_WIDTH = re.compile(r'(?<![\w-])(?:min-|max-)?(?:width|inline-size)(?![\w-])')
MEDIA_CONDITION = re.compile(r'(?:(?!\band\b|\bor\b|,).)+', re.DOTALL)
LENGTH = re.compile(r'(?<![\w.-])(\d*\.?\d+)([a-z]+)')
# include de componente, com os textos entre aspas lidos inteiros: eles podem ter "%" ou a palavra "only".
COMPONENT_INCLUDE = re.compile(
    r'\{%\s*include\s+(?:"components/ui/[^"]*"|\'components/ui/[^\']*\')((?:"[^"]*"|\'[^\']*\'|%(?!\})|[^%"\'])*)%\}'
)
QUOTED = re.compile(r'"[^"]*"|\'[^\']*\'')

# Dívida conhecida: (regra, arquivo) -> (ocorrências aceitas, motivo). Os códigos S, R e D apontam para
# docs/mapeamento-de-fraquezas.md. A lista só pode diminuir: a suíte falha se uma exceção sobrar.
EXCEPTIONS = {
    ('ADMIN-1', 'unidades/admin.py'): (1, 'Decisão: unidades continuam editáveis no admin.'),
    ('CAMADA-1', 'contratos/services.py'): (1, 'D5: usa httpx só para reconhecer a falha de rede.'),
    ('CAMADA-1', 'pagamentos/probe.py'): (1, 'Decisão: medição temporária da fonte, fora das páginas.'),
    ('DINHEIRO-1', 'diarias/mappers.py'): (1, 'Decisão: percentual para desenho, não é dinheiro.'),
    ('ESTILO-1', 'diarias/static/diarias/index.css'): (6, 'R4: paleta própria do mapa.'),
    ('ESTILO-1', 'static/css/components/footer/footer.css'): (9, 'R4.'),
    ('ESTILO-1', 'static/css/components/header/header.css'): (5, 'R4.'),
    ('ESTILO-1', 'static/css/components/page.css'): (9, 'R4.'),
    ('ESTILO-1', 'static/css/components/source-dialog.css'): (5, 'R4.'),
    ('ESTILO-1', 'static/css/components/ui.css'): (28, 'R4: tons dos ícones, sombras e transparências.'),
    ('REUSO-1', 'api/views.py'): (1, 'D1.'),
    ('REUSO-1', 'contratos/mappers.py'): (3, 'D1.'),
    ('REUSO-1', 'contratos/services.py'): (1, 'D2.'),
    ('REUSO-1', 'diarias/destinations.py'): (1, 'D1.'),
    ('REUSO-1', 'diarias/mappers.py'): (2, 'D1.'),
    ('REUSO-1', 'diarias/views.py'): (1, 'D1.'),
    ('REUSO-1', 'pagamentos/mappers.py'): (2, 'D1.'),
    ('REUSO-1', 'pagamentos/services.py'): (1, 'D2.'),
    ('REUSO-1', 'remuneracoes/mappers.py'): (2, 'D1.'),
    ('SEGREDO-1', 'pagamentos/management/commands/sync_payments.py'): (
        1, 'Decisão: PaymentSyncError tem mensagem escrita pelo projeto.',
    ),
    ('SEGREDO-1', 'pagamentos/services.py'): (
        4, 'Decisão: três repassam mensagens escritas pelo projeto; mark_failed guarda só a classe.',
    ),
    ('UI-5', 'templates/pages/errors/error.html'): (1, 'Decisão: a página de erro não usa o cabeçalho de página e precisa do próprio h1.'),
}

HTTP_CLIENTS = ('httpx', 'requests', 'urllib.request', 'urllib3', 'aiohttp', 'http.client')
LOG_METHODS = {'debug', 'info', 'warning', 'error', 'critical', 'exception', 'log'}
# Funções que consultam a fonte, pelo padrão de nomes dos services e dos jobs.
COLLECTORS = re.compile(r'(sync|refresh|verify|collect|run|probe)_[a-z]|call_command$')
SAFE_EXCEPTION_FIELDS = {'__class__', 'status_code', 'code'}
COLOR = re.compile(r'#[0-9a-fA-F]{3,8}\b|\b(?:rgb|hsl)a?\(')
# Auxiliares já repetidos entre os apps; os de portal/formatting.py são lidos do próprio arquivo.
SHARED_HELPERS = {'money', 'text', 'fold', 'percent', 'local_today'}


class Finding(NamedTuple):
    path: str
    line: int
    rule: str

    def __str__(self):
        return f'{self.path}:{self.line} [{self.rule}] {RULES[self.rule]}'


def is_test(path):
    name = path.rsplit('/', 1)[-1]
    return name.startswith('test') and name.endswith('.py')


def imported_names(node):
    """Nomes completos de um import; 'from a import b' vira 'a' e 'a.b'."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        base = '.' * node.level + (node.module or '')
        joiner = '' if base.endswith('.') else '.'
        return [base, *(f'{base}{joiner}{alias.name}' for alias in node.names)]
    return []


def called_name(call):
    """Nome da função chamada: 'print', 'logger.error', 'self.stdout.write'."""
    parts, node = [], call.func
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return '.'.join(reversed(parts))


def is_text(node):
    if isinstance(node, ast.JoinedStr):
        return any(is_text(part) for part in node.values)
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and bool(node.value.strip())


def is_output(call):
    name = called_name(call)
    owner, _, method = name.rpartition('.')
    return (
        name in ('print', 'CommandError') or name.endswith(('stdout.write', 'stderr.write'))
        or (method in LOG_METHODS and owner.rsplit('.', 1)[-1].lower() in ('logger', 'logging', 'log'))
    )


def leaked_exception(node, name, in_output=False):
    """Linhas em que o texto da exceção é usado. Classe, código de status e `raise ... from exc` são seguros."""
    if isinstance(node, ast.Call):
        if called_name(node) in ('type', 'isinstance'):
            return
        in_output = in_output or is_output(node)
    elif isinstance(node, ast.Raise):
        if node.exc and not isinstance(node.exc, ast.Name):
            yield from leaked_exception(node.exc, name, in_output)
        return
    elif isinstance(node, ast.Attribute):
        owner = node.value
        while isinstance(owner, ast.Attribute):
            owner = owner.value
        if isinstance(owner, ast.Name) and owner.id == name:
            if node.attr == 'args' or (in_output and node.attr not in SAFE_EXCEPTION_FIELDS):
                yield node.lineno
            return
    elif isinstance(node, ast.Name) and node.id == name:
        yield node.lineno
    for child in ast.iter_child_nodes(node):
        yield from leaked_exception(child, name, in_output)


def layer_rules(path, node):
    may_use_source = (
        path.startswith(('integrations/', 'tools/')) or path.endswith('/services.py')
        or '/management/commands/' in path
    )
    names = imported_names(node)
    if not may_use_source and any('fiplan_api' in name for name in names):
        yield 'CAMADA-1'
    elif not path.startswith(('integrations/fiplan_api/', 'tools/')) and any(
        name == client or name.startswith(f'{client}.') for name in names for client in HTTP_CLIENTS
    ):
        yield 'CAMADA-1'
    elif isinstance(node, ast.Call) and (path.endswith(('/views.py', '/selectors.py')) or '/templatetags/' in path):
        if COLLECTORS.match(called_name(node).rsplit('.', 1)[-1]):
            yield 'CAMADA-1'
    if not path.endswith('/urls.py') and any(
        'views' in name.split('.') and not name.startswith('django.') for name in names
    ):
        yield 'CAMADA-2'


def secret_rules(tree):
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = called_name(node)
            shows_traceback = any(
                item.arg == 'exc_info' and not (isinstance(item.value, ast.Constant) and not item.value.value)
                for item in node.keywords
            )
            logs_exception = name.endswith('.exception') and bool(node.args)
            if shows_traceback or logs_exception or name.startswith('traceback.'):
                found.add(node.lineno)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            found.update(line for item in node.body for line in leaked_exception(item, node.name))
    return found


def collects_without_protection(tree, handle):
    """O comando importa uma coleta e handle() não tem um `except Exception` que contenha a falha."""
    sources = {name.rsplit('.', 1)[-1] for node in ast.walk(tree) for name in imported_names(node)}
    if not any(COLLECTORS.match(name) or name == 'FiplanClient' for name in sources):
        return False
    return not any(
        isinstance(node, ast.ExceptHandler)
        and (node.type is None or (isinstance(node.type, ast.Name) and node.type.id == 'Exception'))
        and not any(isinstance(item, ast.Raise) and item.exc is None for item in ast.walk(node))
        for node in ast.walk(handle)
    )


def message_rules(path, node):
    if isinstance(node, ast.Assign) and is_text(node.value):
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id.startswith(('INVALID_', 'ERRO_', 'ERROR_')):
                yield node.lineno
            elif isinstance(target, ast.Subscript) and getattr(target.slice, 'value', None) == 'error':
                yield node.lineno
    elif isinstance(node, ast.Dict):
        for key, value in zip(node.keys, node.values, strict=True):
            if isinstance(key, ast.Constant) and key.value == 'error' and is_text(value):
                yield value.lineno
    elif isinstance(node, ast.Call) and path.endswith('/views.py'):
        texts = [item.value for item in node.keywords if item.arg == 'error']
        if called_name(node) == 'HttpResponseBadRequest':
            texts += node.args
        if any(is_text(value) for value in texts):
            yield node.lineno


def float_rules(node):
    if not isinstance(node, ast.Call):
        return
    name = called_name(node).rsplit('.', 1)[-1]
    fixed_number = bool(node.args) and isinstance(node.args[0], ast.Constant) and not isinstance(node.args[0].value, str)
    if (
        name == 'FloatField' or (name == 'float' and not fixed_number)
        or (name == 'Decimal' and fixed_number and isinstance(node.args[0].value, float))
        or (name != 'isinstance' and any(isinstance(item, ast.Name) and item.id == 'float' for item in node.args))
    ):
        yield node.lineno


def repeated_helpers(tree, helpers):
    for node in tree.body:
        name = node.name if isinstance(node, ast.FunctionDef) else ''
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Lambda):
            name = getattr(node.targets[0], 'id', '')
        if name.lstrip('_') in helpers:
            yield node.lineno


def html_rules(node):
    if isinstance(node, ast.Call):
        name = called_name(node).rsplit('.', 1)[-1]
        if name in ('mark_safe', 'SafeString', 'SafeText'):
            yield node.lineno
        elif name == 'format_html' and node.args and not isinstance(node.args[0], ast.Constant):
            yield node.lineno


def python_findings(path, text, helpers):
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return [(exc.lineno or 1, 'SINTAXE')]
    # Migrações repetem o passado; testes montam erros e dados falsos de propósito.
    if '/migrations/' in path or is_test(path):
        return []
    found = [(line, 'SEGREDO-1') for line in secret_rules(tree)]
    if path.endswith('/mappers.py') and not any(
        name.endswith('.mask_cpf') for node in ast.walk(tree) for name in imported_names(node)
    ):
        found.append((1, 'CPF-2'))
    if not path.startswith('portal/'):
        found += [(line, 'REUSO-1') for line in repeated_helpers(tree, helpers)]
    for node in ast.walk(tree):
        found += [(node.lineno, rule) for rule in layer_rules(path, node)]
        found += [(line, 'HTML-1') for line in html_rules(node)]
        if path != 'portal/errors.py':
            found += [(line, 'MENSAGEM-1') for line in message_rules(path, node)]
        found += [(line, 'DINHEIRO-1') for line in float_rules(node)]
        if isinstance(node, ast.ClassDef):
            found += class_findings(path, tree, node)
        if path.endswith('/admin.py') and isinstance(node, ast.Call):
            if called_name(node).endswith('site.register') and len(node.args) == 1:
                found.append((node.lineno, 'ADMIN-1'))
    return found


def class_findings(path, tree, node):
    bases = {base.attr if isinstance(base, ast.Attribute) else getattr(base, 'id', '') for base in node.bases}
    if path.endswith('/admin.py') and 'ModelAdmin' in bases:
        yield node.lineno, 'ADMIN-1'
    if path.endswith('/models.py') or '/models/' in path:
        for item in node.body:
            targets = item.targets if isinstance(item, ast.Assign) else [getattr(item, 'target', None)]
            if any(isinstance(target, ast.Name) and 'cpf' in target.id.lower() for target in targets):
                yield item.lineno, 'CPF-1'
    if '/management/commands/' in path and node.name == 'Command':
        for item in node.body:
            if isinstance(item, ast.FunctionDef) and item.name == 'handle':
                if collects_without_protection(tree, item):
                    yield item.lineno, 'SEGREDO-2'


def line_findings(text, pattern, rule):
    return [(number, rule) for number, line in enumerate(text.splitlines(), 1) for _ in re.finditer(pattern, line)]


def blank(match):
    """Apaga o trecho sem mudar a numeração das linhas."""
    return re.sub(r'[^\n]', ' ', match.group())


def css_findings(text):
    """Cor escrita em uma declaração. Comentário, url(...) e seletor (#id) não contam."""
    text = re.sub(r'/\*.*?\*/|url\([^)]*\)', blank, text, flags=re.DOTALL)
    return [
        (text.count('\n', 0, part.start() + color.start()) + 1, 'ESTILO-1')
        for part in re.finditer(r'[^{};]+(?=([{};]?))', text) if part.group(1) != '{' and ':' in part.group()
        for color in COLOR.finditer(part.group())
    ]


def line_of(text, position):
    return text.count('\n', 0, position) + 1


def template_findings(path, text):
    """Regras do design system que um template mostra sozinho."""
    text = re.sub(r'\{%\s*comment\b.*?\{%\s*endcomment\s*%\}', blank, text, flags=re.DOTALL)
    found = []
    if path not in STYLE_COMPONENTS:
        found += line_findings(text, r'(?i)(?<![\w-])style\s*=|<style\b', 'UI-2')
    if not path.endswith('components/ui/page-hero.html'):
        found += line_findings(text, r'(?i)<h1\b', 'UI-5')
    if path != 'templates/default.html':
        found += [
            (line_of(text, match.start()), 'UI-6')
            for match in re.finditer(r'<script\b(?![^>]*(?<![\w-])src\s*=)', text, flags=re.IGNORECASE)
        ]
    for match in COMPONENT_INCLUDE.finditer(text):
        if 'only' not in QUOTED.sub(' ', match.group(1)).split():
            found.append((line_of(text, match.start()), 'UI-3'))
    return found


def stylesheet_findings(path, text):
    """Seletores ui-* fora dos componentes e larguras de quebra fora do padrão."""
    text = re.sub(r'/\*.*?\*/', blank, text, flags=re.DOTALL)
    found = []
    for prelude in re.finditer(r'[^{};]+(?=\{)', text):
        selector = prelude.group().strip()
        if selector.startswith('@media'):
            found += [(line_of(text, prelude.start() + position), 'UI-7') for position in wrong_widths(prelude.group())]
        elif not selector.startswith('@') and not path.startswith('static/css/components/'):
            found += [
                (line_of(text, prelude.start() + part.start()), 'UI-4')
                for part in re.finditer(r'\.ui-[\w-]+|\[\s*class\b[^\]]*ui-[^\]]*\]', prelude.group())
            ]
    return found


def wrong_widths(prelude):
    """Posições, dentro do prelúdio de um @media, das larguras fora de BREAKPOINTS."""
    for condition in MEDIA_CONDITION.finditer(prelude):
        if not MEDIA_WIDTH.search(condition.group()):
            continue
        for length in LENGTH.finditer(condition.group()):
            if length.group(2) != 'px' or length.group(1) not in BREAKPOINTS:
                yield condition.start() + length.start()


def uncatalogued_components(root=ROOT):
    """Compara os arquivos de components/ui/ com o catálogo; roda na suíte e no CI, como ENV-1.

    Só vale como entrada o nome na primeira coluna de uma tabela.
    """
    catalogue = root / 'docs' / 'design-system.md'
    documented = set()
    if catalogue.exists():
        documented = set(re.findall(r'^\|\s*`([\w/-]+\.html)`', read(catalogue), flags=re.MULTILINE))
    folder = root / 'templates' / 'components' / 'ui'
    return [
        Finding(path.relative_to(root).as_posix(), 1, 'UI-1')
        for path in sorted(folder.rglob('*.html'))
        if path.relative_to(folder).as_posix() not in documented
    ]


def formatting_helpers(root=ROOT):
    source = root / 'portal' / 'formatting.py'
    if not source.exists():
        return SHARED_HELPERS
    names = {node.name for node in ast.parse(source.read_text()).body if isinstance(node, ast.FunctionDef)}
    return SHARED_HELPERS | {name for name in names if not name.startswith('_')}


def check_text(path, text, helpers=None):
    """Violações de um arquivo, sem descontar as exceções. `path` é relativo à raiz."""
    name = path.rsplit('/', 1)[-1]
    if name.endswith('.py'):
        found = python_findings(path, text, formatting_helpers() if helpers is None else helpers)
    elif name.endswith('.html'):
        text = re.sub(r'\{#.*?#\}', blank, text)
        found = line_findings(text, r'\|\s*safe(?:seq)?\b|\{%\s*(?:autoescape\s+off|filter\s+safe)', 'HTML-1')
        found += line_findings(text, rf'style="[^"]*?(?:{COLOR.pattern})', 'ESTILO-1')
        found += template_findings(path, text)
    elif name.endswith('.js'):
        found = line_findings(text, r'\b(?:innerHTML|outerHTML)\s*\+?=(?!=)|insertAdjacentHTML|document\.write', 'HTML-1')
    elif name.endswith('.css'):
        found = stylesheet_findings(path, text)
        if path != 'static/css/tokens.css':
            found += css_findings(text)
    elif re.fullmatch(r'requirements.*\.txt', name):
        found = line_findings(text, r'^(?!\s*(?:#|$|-r )).*$', 'DEP-1')
        lines = text.splitlines()
        pinned = re.compile(r'[\w.\-]+(\[[\w,\-]+\])?==[\w.!+]+\s*(;.*|#.*)?$')
        found = [item for item in found if not pinned.match(lines[item[0] - 1])]
    else:
        found = []
    return sorted(Finding(path, line, rule) for line, rule in found)


VARIABLE = re.compile(
    r"""['"]((?:DB|DATABASE|DJANGO|FIPLAN|PAYMENTS|STATUS|WEB)_[A-Z_]+|APP_VERSION)['"]"""
    r"""|(?:getenv\(|environ(?:\.get\(|\[))\s*['"]([A-Z][A-Z0-9_]+)['"]"""
)


def undocumented_variables(root=ROOT):
    documented = set(re.findall(r'\b[A-Z][A-Z0-9_]+\b', (root / 'README.md').read_text()))
    found = []
    for path in ('InspectGovRR/settings.py', 'integrations/jobs.py'):
        for number, line in enumerate((root / path).read_text().splitlines(), 1):
            for names in VARIABLE.findall(line):
                if not documented.intersection(names):
                    found.append(Finding(path, number, 'ENV-1'))
    return found


def over_limit(findings, exceptions=None):
    """Descarta o que está dentro da dívida aceita; acima dela, mostra todas as ocorrências do arquivo."""
    exceptions = EXCEPTIONS if exceptions is None else exceptions
    totals = Counter((item.rule, item.path) for item in findings)
    return [item for item in findings if totals[item.rule, item.path] > exceptions.get((item.rule, item.path), (0,))[0]]


def stale_exceptions(findings):
    """Exceções maiores que a dívida atual: a correção já foi feita e o limite precisa baixar."""
    totals = Counter((item.rule, item.path) for item in findings)
    return [
        f'{path} [{rule}]: aceita {limit}, restam {totals[rule, path]}'
        for (rule, path), (limit, _) in EXCEPTIONS.items() if totals[rule, path] < limit
    ]


def read(path):
    """Um byte fora de UTF-8 não pode derrubar a verificação."""
    return path.read_text(encoding='utf-8', errors='replace')


def repository_files(root=ROOT):
    for path in sorted(root.rglob('*')):
        relative = path.relative_to(root)
        if path.suffix in CHECKED_SUFFIXES and not SKIPPED_DIRS.intersection(relative.parts):
            yield relative.as_posix()


def check_repository(root=ROOT):
    helpers = formatting_helpers(root)
    findings = [
        item for path in repository_files(root) for item in check_text(path, read(root / path), helpers)
    ]
    return findings + undocumented_variables(root) + uncatalogued_components(root)


def main():
    findings = check_repository()
    problems = [str(item) for item in over_limit(findings)]
    problems += [f'Exceção vencida, reduza em tools/check_rules.py: {item}' for item in stale_exceptions(findings)]
    sys.stdout.write('\n'.join(problems or ['Regras do projeto: nenhuma violação nova.']) + '\n')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
