import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('pagamentos', '0001_initial')]

    operations = [
        migrations.CreateModel(
            name='PaymentMonth',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('year', models.PositiveSmallIntegerField(verbose_name='ano')),
                ('month', models.PositiveSmallIntegerField(verbose_name='mês')),
                ('record_count', models.PositiveIntegerField(default=0, verbose_name='registros')),
                ('total', models.DecimalField(decimal_places=2, default=0, max_digits=22, verbose_name='total')),
                ('fetched_at', models.DateTimeField(blank=True, null=True, verbose_name='coletado em')),
                ('verified_at', models.DateTimeField(blank=True, null=True, verbose_name='conferido em')),
                ('failed_at', models.DateTimeField(blank=True, null=True, verbose_name='falha em')),
                ('failure_type', models.CharField(blank=True, max_length=80, verbose_name='tipo de erro')),
            ],
            options={
                'verbose_name': 'mês de pagamentos',
                'verbose_name_plural': 'meses de pagamentos',
                'ordering': ('-year', 'month'),
                'constraints': [
                    models.UniqueConstraint(fields=('year', 'month'), name='payment_month_once'),
                    models.CheckConstraint(
                        condition=models.Q(('month__gte', 1), ('month__lte', 12)), name='payment_month_valid',
                    ),
                ],
            },
        ),
        migrations.AddField(
            model_name='payment',
            name='month',
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.CASCADE,
                related_name='payments', to='pagamentos.paymentmonth',
            ),
        ),
    ]
