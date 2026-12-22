from django.core.management.base import BaseCommand, CommandError

from diarias.services import describe_dailies, local_year, sync_dailies


class Command(BaseCommand):
    help = 'Atualiza o conjunto de diárias de um exercício.'

    def add_arguments(self, parser):
        parser.add_argument('--year', type=int, default=local_year())

    def handle(self, *args, **options):
        try:
            summary = describe_dailies(sync_dailies(year=options['year']))
        except Exception as exc:
            # O texto do erro pode trazer a URL consultada; o terminal só recebe a classe.
            raise CommandError(f'Sincronização de diárias falhou: {type(exc).__name__}') from None
        self.stdout.write(self.style.SUCCESS(summary))
