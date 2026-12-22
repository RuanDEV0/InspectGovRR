from django.db import models


class CreditorSnapshot(models.Model):
    run = models.ForeignKey('SyncRun', on_delete=models.CASCADE, related_name='creditor_snapshots')
    unit = models.ForeignKey('unidades.Unit', on_delete=models.CASCADE, related_name='creditor_snapshots')
    identifier = models.CharField(max_length=20)
    name = models.CharField(max_length=255)
    fiscal_year = models.PositiveSmallIntegerField()
    nature_code = models.CharField(max_length=20)
    month_start = models.PositiveSmallIntegerField(default=1)
    month_end = models.PositiveSmallIntegerField(default=12)
    total_liquidado = models.DecimalField(max_digits=16, decimal_places=2)
    total_pago = models.DecimalField(max_digits=16, decimal_places=2)
    quantidade_pagamentos = models.PositiveIntegerField()
    collected_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['run', 'unit', 'identifier'],
                name='unique_creditor_snapshot',
            ),
        ]
        indexes = [
            models.Index(fields=['fiscal_year', 'nature_code']),
        ]


class SyncRun(models.Model):
    class Status(models.TextChoices):
        RUNNING = 'running', 'Em andamento'
        SUCCESS = 'success', 'Concluída'
        FAILED = 'failed', 'Falhou'

    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RUNNING)
    fiscal_year = models.PositiveSmallIntegerField()
    nature_code = models.CharField(max_length=20)
    counts = models.JSONField(default=dict)
    error_message = models.TextField(blank=True)

    class Meta:
        ordering = ['-started_at']


class JobSetting(models.Model):
    """O que o agendador viu na última passada: coleta habilitada e intervalo.

    O web não tem as flags do worker; o status lê este registro em vez do ambiente.
    """

    job = models.CharField('coleta', max_length=40, unique=True)
    enabled = models.BooleanField('habilitada')
    interval_seconds = models.PositiveIntegerField('intervalo (s)', null=True, blank=True)
    seen_at = models.DateTimeField('visto em')

    class Meta:
        verbose_name = 'configuração de coleta'
        verbose_name_plural = 'configurações de coleta'

    def __str__(self):
        return self.job


class JobRun(models.Model):
    """Histórico das coletas agendadas. Não guarda mensagem, parâmetro nem dado pessoal."""

    class Status(models.TextChoices):
        RUNNING = 'running', 'Em andamento'
        SUCCESS = 'success', 'Concluída'
        FAILED = 'failed', 'Falhou'

    job = models.CharField('coleta', max_length=40)
    status = models.CharField('situação', max_length=10, choices=Status.choices, default=Status.RUNNING)
    started_at = models.DateTimeField('início', auto_now_add=True)
    finished_at = models.DateTimeField('fim', null=True, blank=True)
    counts = models.JSONField('contagens', default=dict)
    error_type = models.CharField('tipo de erro', max_length=80, blank=True)

    class Meta:
        ordering = ('-started_at', '-id')
        indexes = [models.Index(fields=('job', '-started_at'), name='jobrun_job_started_idx')]
        verbose_name = 'execução de coleta'
        verbose_name_plural = 'execuções de coleta'

    def __str__(self):
        return f'{self.job} em {self.started_at:%d/%m/%Y %H:%M}'
