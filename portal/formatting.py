"""Formatação de valores e datas compartilhada pelos módulos (padrão brasileiro)."""

import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from django.utils import timezone

LOCAL_TIME_ZONE = ZoneInfo('America/Boa_Vista')
MONTHS = (
    'Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho',
    'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro',
)

_SCALES = (
    (Decimal('1e9'), 'bilhão', 'bilhões'),
    (Decimal('1e6'), 'milhão', 'milhões'),
    (Decimal('1e3'), 'mil', 'mil'),
)

# Onze dígitos isolados, em 3, 3, 3 e 2, com ou sem pontuação antes de cada bloco.
CPF = re.compile(r'(?<!\d)\d{3}(\.?)(\d{3})(\.?)(\d{3})(\s?[-./‐‑‒–—]\s?)?\d{2}(?!\d)')
_DASHES = tuple('-‐‑‒–—')
_CENTS = re.compile(r'[.,]\d{1,2}(?!\d)')

def _is_cpf(digits):
    """Confere os dois dígitos verificadores; separa o CPF de um número de processo de onze dígitos."""
    return len(set(digits)) > 1 and all(
        sum(int(digit) * (size + 1 - index) for index, digit in enumerate(digits[:size])) * 10 % 11 % 10
        == int(digits[size])
        for size in (9, 10)
    )


def _mask_match(match):
    first_dot, middle, second_dot, last, separator = match.groups(default='')
    dotted = bool(first_dot and second_dot)
    # Pontuação de CPF: os dois pontos e um separador, ou o traço colado antes dos dois últimos dígitos.
    if not (separator and (dotted or separator in _DASHES)):
        # "123456789.00" é um valor, e não um CPF com ponto.
        if '.' in separator or (not dotted and not separator and _CENTS.match(match.string, match.end())):
            return match[0]
        if not _is_cpf(re.sub(r'\D', '', match[0])):
            return match[0]
    return f'***.{middle}.{last}-**'


def mask_cpf(value):
    """Esconde os três primeiros e os dois últimos dígitos (***.456.789-**).

    Número com a pontuação de CPF é sempre mascarado; nos demais formatos, só com os dígitos verificadores certos.
    CPF separado por espaços não é reconhecido.
    """
    return CPF.sub(_mask_match, value)


def is_masked_cpf(text):
    """O texto é só um CPF mascarado; não serve como nome de cargo ou de outra coisa."""
    return bool(re.fullmatch(r'\*{3}\.\d{3}\.\d{3}-\*{2}', text.strip()))


def role_label(role):
    """Cargo que é só um CPF mascarado não diz nada a quem lê."""
    return 'Cargo não informado' if is_masked_cpf(role) else role


def mask_cpf_in(value, key=''):
    """Aplica mask_cpf aos textos de um JSON. Identificadores e links ficam como estão."""
    if isinstance(value, dict):
        return {name: mask_cpf_in(item, name) for name, item in value.items()}
    if isinstance(value, list):
        return [mask_cpf_in(item, key) for item in value]
    if isinstance(value, str) and key not in ('id', 'supplier') and not key.endswith(('_id', '_url')):
        return mask_cpf(value)
    return value


def _number(value, places):
    return f'{value:,.{places}f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def brl(value):
    if value is None:
        return 'Não informado'
    return f'R$ {_number(Decimal(value), 2)}'


def brl_compact(value):
    """R$ 11,98 bilhões: leitura rápida; exiba o valor completo junto."""
    if value is None:
        return 'Não informado'
    amount = Decimal(value)
    for divisor, singular, plural in _SCALES:
        if abs(amount) >= divisor:
            scaled = (amount / divisor).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            text = _number(scaled, 2).rstrip('0').rstrip(',')
            return f'R$ {text} {plural if abs(scaled) >= 2 else singular}'
    return brl(amount)


def percentage(value):
    """1.237,0: percentual com uma casa e separador de milhar."""
    return _number(Decimal(value), 1)


def count(value):
    """14.232: contagens longas com separador, sem depender do locale do template."""
    return _number(Decimal(value).quantize(Decimal('1'), rounding=ROUND_HALF_UP), 0)


def quantity(value):
    """7,5 ou 12: quantidades da fonte sem zeros à direita."""
    if value is None:
        return 'Não informado'
    return _number(Decimal(value), 2).rstrip('0').rstrip(',')


def br_date(value):
    if not value:
        return ''
    if isinstance(value, str):
        value = date.fromisoformat(value[:10])
    return value.strftime('%d/%m/%Y')


def local_datetime(value):
    if value is None:
        return ''
    return timezone.localtime(value, LOCAL_TIME_ZONE).strftime('%d/%m/%Y às %H:%M')


def month_range(year, start, end):
    if start == end:
        return f'{MONTHS[start - 1]} de {year}'
    return f'{MONTHS[start - 1]} a {MONTHS[end - 1]} de {year}'
