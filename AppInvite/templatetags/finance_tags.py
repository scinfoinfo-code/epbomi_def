from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

from django import template

register = template.Library()

ESPACE_INSECABLE = "\u00a0"


@register.filter(name='monnaie')
def monnaie(valeur):
    """Formate un montant avec séparateur de milliers : 1000 -> « 1 000 »,
    12000000 -> « 12 000 000 » (espace insécable, pas de décimales).

    Valeur vide ou invalide -> « 0 ». Les montants négatifs gardent leur signe.
    """
    try:
        nombre = Decimal(str(valeur if valeur not in (None, '') else 0).replace(',', '.').replace(' ', '').replace('\u00a0', ''))
    except (InvalidOperation, ValueError):
        return "0"
    entier = int(nombre.quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    signe = '-' if entier < 0 else ''
    return signe + f"{abs(entier):,}".replace(',', ESPACE_INSECABLE)
