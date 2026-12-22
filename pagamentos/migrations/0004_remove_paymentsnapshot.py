import django.db.models.deletion
from django.db import migrations, models


def drop_unassigned_rows(apps, schema_editor):
    """Um worker antigo ainda ativo pode gravar linhas sem mês depois da migração anterior."""
    apps.get_model('pagamentos', 'Payment').objects.filter(month__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [('pagamentos', '0003_move_published_rows')]

    operations = [
        migrations.RunPython(drop_unassigned_rows, migrations.RunPython.noop),
        migrations.RemoveConstraint(model_name='payment', name='payment_document_in_snapshot'),
        migrations.RemoveIndex(model_name='payment', name='payment_snapshot_date_idx'),
        migrations.RemoveIndex(model_name='payment', name='payment_snapshot_unit_idx'),
        migrations.RemoveIndex(model_name='payment', name='payment_snapshot_nature_idx'),
        migrations.RemoveField(model_name='payment', name='snapshot'),
        migrations.DeleteModel(name='PaymentSnapshot'),
        migrations.AlterField(
            model_name='payment',
            name='month',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='payments', to='pagamentos.paymentmonth',
            ),
        ),
        migrations.AddConstraint(
            model_name='payment',
            constraint=models.UniqueConstraint(
                fields=('month', 'unit_code', 'number'), name='payment_document_in_month',
            ),
        ),
        migrations.AddIndex(
            model_name='payment',
            index=models.Index(fields=['month', '-paid_on', '-id'], name='payment_month_date_idx'),
        ),
        migrations.AddIndex(
            model_name='payment',
            index=models.Index(fields=['month', 'unit_code', '-paid_on'], name='payment_month_unit_idx'),
        ),
        migrations.AddIndex(
            model_name='payment',
            index=models.Index(fields=['month', 'nature_code'], name='payment_month_nature_idx'),
        ),
    ]
