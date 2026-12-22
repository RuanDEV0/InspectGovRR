from django.shortcuts import render

from portal.errors import PUBLIC_ERRORS
from portal.formatting import count
from portal.glossary import terms
from portal.modules import current_module

from .kinds import group_units
from .models import Unit

READ = 'O portal agrupa os órgãos por tipo a partir do nome; a fonte não informa essa classificação.'


def list_units(request):
    units = Unit.objects.order_by('name')
    groups = group_units(units)
    context = {
        'groups': groups,
        'glossary': terms('unidade', 'fundo', 'tesouro'),
        'no_data_message': PUBLIC_ERRORS['DADOS-001']['message'],
    }
    if groups:
        total = sum(len(group['units']) for group in groups)
        context.update({
            'detail': f'{count(total)} órgãos e fundos',
            'read': READ,
            'how': {'source_name': current_module('unidades').official},
            'nav': [
                *((f'{group["title"]} ({len(group["units"])})', f'tipo-{group["slug"]}') for group in groups),
                ('Como ler', 'como-ler'),
            ],
        })
    return render(request, 'unidades/index.html', context)
