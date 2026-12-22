"""Cliente HTTP da API Fiplan, sem dependência dos modelos do portal."""

import json
import os
import time

import httpx
import ijson
from django.conf import settings

# A fonte emite tokens de 24 horas. Ficam só na memória do processo, nunca no banco.
TOKEN_SECONDS = 23 * 60 * 60
_tokens = {}

# Limite do JSON descompactado de cada exportação lida por inteiro (hoje, Diárias ocupa cerca de 17 MB).
EXPORT_LIMITS = {'dailies': 64 * 1024 * 1024, 'contracts': 32 * 1024 * 1024}
TIMEOUTS = {
    'job': httpx.Timeout(60.0),
    # Reservado: nenhuma página consulta a fonte hoje (consulta ao vivo descartada em 16/12/2026).
    'live': httpx.Timeout(connect=3.0, read=8.0, write=5.0, pool=2.0),
}


class ArrayReader:
    """Entrega o corpo ao ijson aos poucos, conferindo o tamanho e o formato de lista."""

    def __init__(self, chunks, max_bytes):
        self.chunks = chunks
        self.max_bytes = max_bytes
        self.received = 0
        self.checked = False

    def read(self, size):
        if size == 0:
            return b''
        for chunk in self.chunks:
            self.received += len(chunk)
            if self.received > self.max_bytes:
                raise ValueError('Exportação acima do limite.')
            if not self.checked:
                start = chunk.lstrip()
                if not start:
                    continue
                if not start.startswith(b'['):
                    raise ValueError('A exportação deve ser uma lista.')
                self.checked = True
            return chunk
        if not self.checked:
            raise ValueError('Exportação vazia.')
        return b''


class FiplanClient:
    BASE_URL = 'https://api2.transparencia.rr.gov.br/transparencia'

    def __init__(self, username=None, password=None, transport=None, profile='job', token_cache=None):
        self.username = username if username is not None else os.environ.get('FIPLAN_USERNAME', settings.FIPLAN_USERNAME)
        self.password = password if password is not None else os.environ.get('FIPLAN_PASSWORD', settings.FIPLAN_PASSWORD)
        if not self.username or not self.password:
            raise ValueError('Configure FIPLAN_USERNAME e FIPLAN_PASSWORD no .env')
        self.http = httpx.Client(timeout=TIMEOUTS[profile], transport=transport)
        # Um transporte injetado (testes) não compartilha tokens com as chamadas reais.
        if token_cache is None:
            token_cache = _tokens if transport is None else {}
        self._token_cache = token_cache

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.http.close()

    def get_token(self):
        response = self.http.post(
            f'{self.BASE_URL}/oauth/token',
            params={'grant_type': 'client_credentials'},
            auth=(self.username, self.password),
        )
        response.raise_for_status()
        token = response.json().get('access_token')
        if not token:
            raise ValueError('A API Fiplan não retornou access_token')
        self._token_cache[self.username] = (token, time.monotonic() + TOKEN_SECONDS)
        return token

    def _headers(self, renew=False):
        token, expires = self._token_cache.get(self.username, (None, 0))
        if renew or token is None or time.monotonic() >= expires:
            token = self.get_token()
        return {'Authorization': f'Bearer {token}'}

    def _get(self, path, params=None):
        url = f'{self.BASE_URL}{path}'
        response = self.http.get(url, params=params, headers=self._headers())
        if response.status_code == 401:
            response = self.http.get(url, params=params, headers=self._headers(renew=True))
        response.raise_for_status()
        return response.json()

    def _get_list(self, path, params=None, *, max_bytes):
        """Exportação em lista, com limite de bytes e recusa de corpo que não seja lista."""
        headers = self._headers()
        for attempt in range(2):
            with self.http.stream('GET', f'{self.BASE_URL}{path}', params=params, headers=headers) as response:
                if response.status_code != 401 or attempt:
                    response.raise_for_status()
                    chunks, size = [], 0
                    for chunk in response.iter_bytes(chunk_size=64 * 1024):
                        size += len(chunk)
                        if size > max_bytes:
                            raise ValueError('A resposta da fonte passou do tamanho máximo.')
                        chunks.append(chunk)
                    break
            headers = self._headers(renew=True)
        data = json.loads(b''.join(chunks))
        if not isinstance(data, list):
            raise ValueError('A fonte não devolveu uma lista.')
        return data

    def get_units(self):
        return self._get('/api/v1/unidades-orcamentarias')

    def get_top_revenue_units(self, fiscal_year, month_start, month_end, top=5):
        return self._get(
            '/api/v1/receita-arrecadada/top-valor-total-uo',
            params={
                'codExercicio': fiscal_year,
                'mesInicio': month_start,
                'mesFim': month_end,
                'top': top,
            },
        )

    def get_new_dailies(self, year, page=0, size=100, unit=None):
        params = {'cdExercicio': year, 'page': page, 'size': size}
        if unit is not None:
            params['cdUnidadeOrcamentaria'] = unit
        return self._get('/api/v1/novo_diarias', params=params)

    def get_dailies_export(self, year):
        # Os campos de data são obrigatórios: lançamentos sem data de viagem não vêm nesta exportação.
        return self._get_list(
            '/api/v1/novo_diarias/json',
            params={
                'cdExercicio': year,
                'anoInicioDataInicioViagem': 2000,
                'anoFimDataInicioViagem': year + 1,
                'mesInicioDataInicioViagem': 1,
                'mesFimDataInicioViagem': 12,
            },
            max_bytes=EXPORT_LIMITS['dailies'],
        )

    def get_dailies_agency_totals(self, year):
        return self._get('/api/v1/novo_diarias/total-por-ano-uo', params={'cdExercicio': year})

    def get_payments_page(self, filters, *, page=0, size=1):
        return self._get('/api/v1/pagamento', {**filters, 'page': page, 'size': size})

    def iter_export(self, path, params=None, *, max_bytes):
        """Percorre uma exportação em lista sem guardar o JSON inteiro na memória."""
        headers = self._headers()
        for attempt in range(2):
            with self.http.stream('GET', f'{self.BASE_URL}{path}', params=params, headers=headers) as response:
                if response.status_code != 401 or attempt:
                    response.raise_for_status()
                    reader = ArrayReader(response.iter_bytes(chunk_size=64 * 1024), max_bytes)
                    yield from ijson.items(reader, 'item')
                    return
            headers = self._headers(renew=True)

    def iter_payments_export(self, filters):
        # Limita o JSON descompactado de um mês.
        return self.iter_export('/api/v1/pagamento/json', filters, max_bytes=32 * 1024 * 1024)

    def get_payroll_ranking(self, year, month, limit=50):
        return self._get('/api/v1/remuneracoes/rankingTotalBruto', params={
            'ano': year, 'mes': month, 'limit': limit,
        })

    def get_payroll_details(self, year, month, cpf, page=0, size=100):
        return self._get('/api/v1/remuneracoes', params={
            'ano': year, 'mes': month, 'cpf': cpf, 'page': page, 'size': size,
        })

    def get_contracts(self, start, end):
        """Todos os contratos com vigência no intervalo (datas yyyy-MM-dd)."""
        return self._get_list(
            '/api/v1/contratos/json', params={'vigenciaInicio': start, 'vigenciaFim': end},
            max_bytes=EXPORT_LIMITS['contracts'],
        )

    def get_contracts_page(self, start, end, page=0, size=1):
        return self._get('/api/v1/contratos', params={
            'vigenciaInicio': start, 'vigenciaFim': end, 'page': page, 'size': size,
        })

    def get_contract_yearly_totals(self):
        return self._get('/api/v1/contratos/totais-contratos-pagos-por-ano')

    def get_contract_additives(self, contract_id):
        return self._get(f'/api/v1/aditivo-contratos/termo-aditivo/{int(contract_id)}')

    def get_contract_inspectors(self, contract_id):
        return self._get(f'/api/v1/fiscais-contrato/{int(contract_id)}')

    def get_creditor_stats(self, unit_code, fiscal_year, nature_code, page=1, page_size=50):
        return self._get(
            '/api/v1/execucao-orcamentaria/estatisticas-por-credor/',
            params={
                'exercicio': fiscal_year,
                'limitePorPagina': page_size,
                'pagina': page,
                'mesInicio': 1,
                'mesFim': 12,
                'unidadeOrcamentaria': unit_code,
                'codigoNaturezaDespesa': nature_code,
            },
        )
