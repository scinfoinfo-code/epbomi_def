from django import template

register = template.Library()


@register.filter
def total(valeur):
    """Nombre total d'éléments d'une liste paginée (sinon `length` classique)."""
    paginator = getattr(valeur, 'paginator', None)
    return paginator.count if paginator is not None else len(valeur)


@register.simple_tag(takes_context=True)
def url_page(context, numero):
    """Adresse de la page `numero` en conservant les filtres de recherche."""
    params = context['request'].GET.copy()
    params.pop('tout', None)
    params['page'] = numero
    return '?' + params.urlencode()
