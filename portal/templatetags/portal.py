from django import template
from django.template.loader import get_template
from django.templatetags.static import static
from django.urls import reverse
from django.utils.html import format_html

from portal import formatting
from portal.glossary import TERMS

register = template.Library()
register.filter('brl', formatting.brl)
register.filter('brl_compact', formatting.brl_compact)
register.filter('count', formatting.count)
register.filter('quantity', formatting.quantity)


@register.simple_tag
def icon(name, css_class='', tone=''):
    """Ícone decorativo do sprite; o texto ao lado carrega o significado.

    Com `tone`, vira um ícone de destaque em duas cores (classe ui-glyph).
    """
    if tone:
        css_class = f'ui-glyph tone-{tone} {css_class}'.strip()
    return format_html(
        '<svg class="ui-icon {}" aria-hidden="true" focusable="false"><use href="{}#{}"></use></svg>',
        css_class, static('img/icons.svg'), name,
    )


@register.simple_tag
def term(slug, label=''):
    """Palavra técnica sublinhada, com link para a explicação em /entenda/."""
    item = TERMS[slug]
    return format_html('<a class="ui-term" href="{}#{}">{}</a>', reverse('glossary'), slug, label or item.term)


@register.simple_block_tag
def scope(content, chips=(), clear_url='', action='', expanded=False, submit='Aplicar'):
    """Barra de recorte: os campos vão entre {% scope %} e {% endscope %}, em um formulário GET."""
    return get_template('components/ui/scope.html').render({
        'body': content, 'chips': chips, 'clear_url': clear_url, 'action': action, 'open': expanded, 'submit': submit,
    })
