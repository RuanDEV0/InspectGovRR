from django.core.management.base import BaseCommand, CommandError

from integrations.jobs import JOBS, describe, execute
from integrations.models import JobRun


class Command(BaseCommand):
    help = 'Executa agora uma coleta, mesmo em dia ou desabilitada no agendamento.'

    def add_arguments(self, parser):
        parser.add_argument('job', choices=sorted(JOBS))

    def handle(self, *args, **options):
        try:
            run = execute(JOBS[options['job']])
        except Exception as exc:
            raise CommandError(f'Falha antes de concluir a coleta: {type(exc).__name__}.') from None
        if run is None:
            raise CommandError('Esta coleta já está em andamento.')
        if run.status != JobRun.Status.SUCCESS:
            raise CommandError(describe(run))
        self.stdout.write(self.style.SUCCESS(describe(run)))
