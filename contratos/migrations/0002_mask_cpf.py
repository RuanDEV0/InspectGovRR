"""Mascara o CPF que já estava gravado em textos livres. Não há volta: o texto original não é guardado."""

from django.db import migrations

from portal.formatting import mask_cpf_in

FIELDS = {
    'Contract': ('supplier_name', 'subject', 'agency_name', 'number', 'kind', 'situation', 'sei_number'),
    'ContractSnapshot': ('summary', 'agencies', 'suppliers', 'history'),
    'ContractDetail': ('additives', 'inspectors'),
}


def mask_stored_cpf(apps, schema_editor):
    for model_name, fields in FIELDS.items():
        for row in apps.get_model('contratos', model_name).objects.only('pk', *fields).iterator():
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
    dependencies = [('contratos', '0001_initial')]
    operations = [migrations.RunPython(mask_stored_cpf, migrations.RunPython.noop)]
