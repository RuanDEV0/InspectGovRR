from calendar import monthrange
from datetime import date

from django.db import models
from django.db.models import Q
from django.utils import timezone

from portal.formatting import LOCAL_TIME_ZONE, MONTHS


class PaymentMonth(models.Model):
    """Unidade de publicação. ``fetched_at`` vazio significa mês ainda não publicado."""

    year = models.PositiveSmallIntegerField('ano')
    month = models.PositiveSmallIntegerField('mês')
    record_count = models.PositiveIntegerField('registros', default=0)
    total = models.DecimalField('total', max_digits=22, decimal_places=2, default=0)
    fetched_at = models.DateTimeField('coletado em', null=True, blank=True)
    verified_at = models.DateTimeField('conferido em', null=True, blank=True)
    failed_at = models.DateTimeField('falha em', null=True, blank=True)
    failure_type = models.CharField('tipo de erro', max_length=80, blank=True)

    class Meta:
        ordering = ('-year', 'month')
        verbose_name = 'mês de pagamentos'
        verbose_name_plural = 'meses de pagamentos'
        constraints = [
            models.UniqueConstraint(fields=('year', 'month'), name='payment_month_once'),
            models.CheckConstraint(condition=Q(month__gte=1, month__lte=12), name='payment_month_valid'),
        ]

    def __str__(self):
        return f'{self.month:02d}/{self.year}'

    @property
    def is_closed(self):
        """Coletado ou conferido depois do último dia do mês, no horário de Roraima."""
        checked = self.verified_at or self.fetched_at
        if checked is None:
            return False
        last_day = date(self.year, self.month, monthrange(self.year, self.month)[1])
        return timezone.localtime(checked, LOCAL_TIME_ZONE).date() > last_day

    @property
    def partial_note(self):
        """Mês coletado antes de acabar: o período que o inclui precisa dizer isso."""
        collected = timezone.localtime(self.fetched_at, LOCAL_TIME_ZONE)
        if (collected.year, collected.month) != (self.year, self.month):
            return ''
        return f' · {MONTHS[self.month - 1].lower()} parcial'

    @classmethod
    def published(cls, year):
        """Meses publicados sem lacuna desde janeiro: só eles formam um período comparável."""
        rows = []
        for row in cls.objects.filter(year=year, fetched_at__isnull=False).order_by('month'):
            if row.month != len(rows) + 1:
                break
            rows.append(row)
        return rows

    @classmethod
    def closed(cls, year):
        """Meses publicados e encerrados, em sequência desde janeiro."""
        rows = []
        for row in cls.published(year):
            if not row.is_closed:
                break
            rows.append(row)
        return rows

    @classmethod
    def comparable_years(cls):
        """Ano mais recente que pode ser comparado e os anos anteriores disponíveis para ele.

        Devolve ``(ano, {ano: meses encerrados})``, com o ano atual e os de referência.
        """
        closed = {year: cls.closed(year) for year in cls.published_years()}
        closed = {year: rows for year, rows in closed.items() if rows}
        years = sorted(closed, reverse=True)
        if len(years) < 2:
            return None, {}
        return years[0], closed

    @classmethod
    def published_years(cls):
        # Um ano sem nenhum registro em janeiro ainda não tem o que mostrar.
        return list(cls.objects.filter(month=1, fetched_at__isnull=False, record_count__gt=0)
                    .order_by('-year').values_list('year', flat=True))


class Payment(models.Model):
    month = models.ForeignKey(PaymentMonth, on_delete=models.CASCADE, related_name='payments')
    paid_on = models.DateField()
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    unit_code = models.CharField(max_length=20)
    unit_name = models.CharField(max_length=255)
    nature_code = models.CharField(max_length=20, blank=True)
    nature_name = models.CharField(max_length=255, blank=True)
    expense_type = models.CharField(max_length=255, blank=True)
    creditor_kind = models.CharField(max_length=12, blank=True)
    creditor_name = models.CharField(max_length=255, blank=True)
    number = models.CharField(max_length=24)
    commitment = models.CharField(max_length=24, blank=True)
    settlement = models.CharField(max_length=24, blank=True)
    process = models.CharField(max_length=40, blank=True)
    process_url = models.URLField(max_length=500, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('month', 'unit_code', 'number'), name='payment_document_in_month'),
        ]
        indexes = [
            models.Index(fields=('month', '-paid_on', '-id'), name='payment_month_date_idx'),
            models.Index(fields=('month', 'unit_code', '-paid_on'), name='payment_month_unit_idx'),
            models.Index(fields=('month', 'nature_code'), name='payment_month_nature_idx'),
        ]
