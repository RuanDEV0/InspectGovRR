import json
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from integrations.fiplan_api.client import FiplanClient
from pagamentos.probe import DEFAULT_FILE, check_filters, probe_years, series, summarize
from portal.formatting import LOCAL_TIME_ZONE


class Command(BaseCommand):
    help = 'Registra contagem, soma e hash de cada mês de pagamentos na fonte, sem guardar registros.'

    def add_arguments(self, parser):
        parser.add_argument('--ano', type=int, action='append', help='Padrão: ano corrente e anterior.')
        parser.add_argument('--filtros', action='store_true', help='Confere os filtros no último mês fechado.')
        parser.add_argument('--relatorio', action='store_true', help='Só resume a série já gravada.')
        parser.add_argument('--arquivo', default=DEFAULT_FILE)

    def handle(self, *args, **options):
        if options['relatorio']:
            return self.report(Path(settings.BASE_DIR) / options['arquivo'])
        try:
            with FiplanClient() as api, series(options['arquivo']) as write:
                if options['filtros']:
                    today = datetime.now(LOCAL_TIME_ZONE).date()
                    year, month = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
                    for result in check_filters(api, year, month):
                        self.stdout.write(write('filter', {'year': year, 'month': month, **result}))
                else:
                    for line in probe_years(api, write, options['ano']):
                        self.stdout.write(line)
        except Exception as exc:
            raise CommandError(f'Medição falhou ({type(exc).__name__}).') from None

    def report(self, path):
        if not path.exists():
            raise CommandError('Ainda não há medições gravadas.')
        summary = summarize([json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line])
        days = summary['days']
        if not days:
            raise CommandError('Ainda não há medições de meses gravadas.')
        p50, p95 = summary['latency']
        self.stdout.write(f'Dias medidos: {len(days)} ({days[0]} a {days[-1]})')
        self.stdout.write(f'Latência da contagem: p50 {p50} ms, p95 {p95} ms')
        for (year, month), item in sorted(summary['months'].items()):
            changes = '; '.join(f"{c['at']} registros {c['count']:+d}, soma {c['total']}" for c in item['changes'])
            self.stdout.write(
                f'{month:02d}/{year}: {item["count"]} registros, falhas {item["failures"]}, '
                f'mudanças {len(item["changes"])}' + (f' ({changes})' if changes else '')
            )
