"""Mascara o CPF que já estava gravado em textos livres. Não há volta: o texto original não é guardado."""

from django.db import migrations

from portal.formatting import mask_cpf_in

FIELDS = {
    'DailyTrip': ('name', 'role', 'destination', 'reason', 'agency', 'process'),
    'DailySnapshot': ('summary',),
}


def mask_stored_cpf(apps, schema_editor):
    for model_name, fields in FIELDS.items():
        for row in apps.get_model('diarias', model_name).objects.only('pk', *fields).iterator():
            changed = []
            for field in fields:
                value = getattr(row, field)
                masked = mask_cpf_in(value, field)
                if masked != value:
                    setattr(row, field, masked)
                    changed.append(field)
            if changed:
                row.save(update_fields=changed)


class Migration(migrations.Migration):
    dependencies = [('diarias', '0004_trips_and_summary')]
    operations = [migrations.RunPython(mask_stored_cpf, migrations.RunPython.noop)]
