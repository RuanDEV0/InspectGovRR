from django.core.management import call_command
from django.db import migrations


def create_cache_table(apps, schema_editor):
    """Cria a tabela do DatabaseCache junto com o esquema; não faz nada se já existir."""
    call_command('createcachetable', database=schema_editor.connection.alias, verbosity=0)


class Migration(migrations.Migration):
    dependencies = [('integrations', '0007_jobrun')]
    operations = [migrations.RunPython(create_cache_table, migrations.RunPython.noop)]
