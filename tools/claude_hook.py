"""Hook do Claude Code: confere o arquivo recém-editado e devolve as violações ao assistente.

Lê o JSON do evento PostToolUse na entrada. Código de saída 2 entrega o texto de erro ao
assistente, que corrige antes de seguir; 0 não diz nada. Configurado em .claude/settings.json.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import check_rules


def ruff_problems(root, path):
    local = root / '.venv' / 'bin' / 'ruff'
    ruff = str(local) if local.exists() else shutil.which('ruff')
    if not ruff:
        return [], 'Ruff não encontrado: rode "pip install -r requirements-dev.txt". Só as regras do projeto foram vistas.'
    # F401 fica para a suíte e o CI: é comum adicionar o import em uma edição e o uso na seguinte.
    command = [
        ruff, 'check', '--quiet', '--no-fix', '--force-exclude', '--output-format', 'concise', '--extend-ignore', 'F401',
        path,
    ]
    result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=20, check=False)
    if result.returncode > 1:
        return [], 'O Ruff não conseguiu rodar; confira ruff.toml.'
    return result.stdout.splitlines(), ''


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        event = None
    root = Path(os.environ.get('CLAUDE_PROJECT_DIR') or check_rules.ROOT).resolve()
    details = event.get('tool_input') if isinstance(event, dict) else None
    edited = details.get('file_path') if isinstance(details, dict) else None
    if not edited or not isinstance(edited, str):
        return 0
    file = (root / edited).resolve()
    if not file.is_relative_to(root) or not file.is_file():
        return 0
    path = file.relative_to(root).as_posix()
    if check_rules.SKIPPED_DIRS.intersection(Path(path).parts):
        return 0
    if file.suffix not in check_rules.CHECKED_SUFFIXES:
        return 0

    findings = check_rules.check_text(path, check_rules.read(file), check_rules.formatting_helpers(root))
    problems = [str(item) for item in check_rules.over_limit(findings)]
    notice = ''
    if file.suffix == '.py':
        style, notice = ruff_problems(root, path)
        problems += style
    if problems:
        sys.stderr.write('\n'.join([
            'A edição foi gravada, mas viola regras do projeto. Corrija antes de seguir:', *problems,
            'Não aumente EXCEPTIONS nem use noqa para passar; se a regra não couber aqui, pergunte à pessoa.',
        ]) + '\n')
        return 2
    if notice:
        sys.stdout.write(json.dumps({'systemMessage': notice}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
