from django.core.management.base import BaseCommand, CommandError

from integrations.jobs import describe, run_due_jobs
from integrations.models import JobRun


class Command(BaseCommand):
    help = 'Executa uma vez as coletas habilitadas e vencidas. Indicado para cron ou agendador externo.'

    def handle(self, *args, **options):
        failed, ran = [], 0
        try:
            for run in run_due_jobs():
                ran += 1
                if run.status == JobRun.Status.SUCCESS:
                    self.stdout.write(self.style.SUCCESS(describe(run)))
                else:
                    failed.append(run.job)
                    self.stderr.write(describe(run))
        except Exception as exc:
            # Um erro de conexão traz host e usuário do banco; o log de um CI público só recebe a classe.
            raise CommandError(f'Falha antes de concluir as coletas: {type(exc).__name__}.') from None
        if failed:
            raise CommandError(f'Coletas com falha: {", ".join(failed)}.')
        if not ran:
            self.stdout.write('Nenhuma coleta vencida e habilitada.')
