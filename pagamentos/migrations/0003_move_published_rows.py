from django.db import migrations
from django.db.models import Count, Sum


def move_published_rows(apps, schema_editor):
    """Distribui o conjunto publicado de cada ano pelos meses e descarta as demais cópias."""
    Snapshot = apps.get_model('pagamentos', 'PaymentSnapshot')
    Month = apps.get_model('pagamentos', 'PaymentMonth')
    Payment = apps.get_model('pagamentos', 'Payment')
    for snapshot in Snapshot.objects.filter(status='published'):
        for number in range(1, snapshot.month_end + 1):
            rows = Payment.objects.filter(snapshot=snapshot, paid_on__month=number)
            sums = rows.aggregate(count=Count('pk'), total=Sum('amount'))
            month = Month.objects.create(
                year=snapshot.year, month=number, record_count=sums['count'], total=sums['total'] or 0,
                fetched_at=snapshot.finished_at, verified_at=snapshot.finished_at,
            )
            rows.update(month=month)
        # Uma coleta que falhou depois da publicada mantém o aviso de atualização não concluída.
        failure = Snapshot.objects.filter(
            year=snapshot.year, status='failed', id__gt=snapshot.pk, month_end__gte=snapshot.month_end,
        ).order_by('-id').first()
        if failure:
            Month.objects.filter(year=snapshot.year, month=snapshot.month_end).update(
                failed_at=failure.finished_at or failure.started_at, failure_type=failure.failure_type,
            )
    Payment.objects.filter(month__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [('pagamentos', '0002_paymentmonth')]
    # Sem reversão: as cópias substituídas são apagadas. Para voltar, restaure um backup ou recolete.
    operations = [migrations.RunPython(move_published_rows)]
