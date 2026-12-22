from django.core.management.base import BaseCommand, CommandError

from pagamentos.services import PaymentSyncError, describe_payments, sync_payments


class Command(BaseCommand):
    help = 'Recoleta, confere e publica os pagamentos mês a mês.'

    def add_arguments(self, parser):
        parser.add_argument('--year', type=int)
        parser.add_argument('--month-end', type=int, help='Último mês do recorte a partir de janeiro.')
        parser.add_argument('--month', type=int, action='append', help='Recoleta só este mês; pode repetir.')
        parser.add_argument(
            '--accept-empty', action='store_true',
            help='Aceita que a fonte devolva 0 registros para um mês que já tinha dados.',
        )

    def handle(self, *args, **options):
        try:
            periods = sync_payments(
                year=options['year'], month_end=options['month_end'], months=options['month'],
                accept_empty=options['accept_empty'],
            )
        except PaymentSyncError as exc:
            raise CommandError(str(exc)) from None
        except Exception as exc:
            # Falha inesperada pode trazer URL da fonte ou dados de conexão; o terminal só recebe a classe.
            raise CommandError(f'Sincronização de pagamentos falhou: {type(exc).__name__}') from None
        self.stdout.write(self.style.SUCCESS(describe_payments(periods)))
