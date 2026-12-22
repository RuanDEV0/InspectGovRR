"""Laço local que dispara as coletas vencidas. O estado fica no banco, em JobRun."""

import signal
from threading import Event

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from integrations.jobs import describe, reload_env, run_due_jobs
from integrations.models import JobRun

POLL_SECONDS = 15


class Command(BaseCommand):
    help = 'Observa o .env e executa as coletas habilitadas quando vencem.'

    def handle(self, *args, **options):
        stop = Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        self.stdout.write('Agendador iniciado; observando o arquivo .env.')

        while not stop.is_set():
            try:
                reload_env()
                close_old_connections()
                for run in run_due_jobs(should_stop=stop.is_set):
                    if run.status == JobRun.Status.SUCCESS:
                        self.stdout.write(self.style.SUCCESS(describe(run)))
                    else:
                        self.stderr.write(describe(run))
            except Exception as exc:
                self.stderr.write(f'Agendador: configuração ou banco indisponível ({type(exc).__name__}).')
            stop.wait(POLL_SECONDS)
