"""Mascara o CPF já gravado em folha, receita, unidades e credores. Não há volta."""

from django.db import migrations

from portal.formatting import mask_cpf_in

FIELDS = {
    ('remuneracoes', 'PayrollSnapshot'): 'rows',
    ('receita_arrecadada', 'RevenueSnapshot'): 'rows',
    ('unidades', 'Unit'): 'name',
    ('integrations', 'CreditorSnapshot'): 'name',
}


def mask_stored_cpf(apps, schema_editor):
    for (app, model_name), field in FIELDS.items():
        for row in apps.get_model(app, model_name).objects.only('pk', field).iterator():
            value = getattr(row, field)
            masked = mask_cpf_in(value, field)
            if masked != value:
                setattr(row, field, masked)
                row.save(update_fields=[field])


class Migration(migrations.Migration):
    dependencies = [
        ('integrations', '0010_remove_legacy_daily_credor'),
        ('receita_arrecadada', '0001_initial'),
        ('remuneracoes', '0001_initial'),
        ('unidades', '0001_initial'),
    ]
    operations = [migrations.RunPython(mask_stored_cpf, migrations.RunPython.noop)]
