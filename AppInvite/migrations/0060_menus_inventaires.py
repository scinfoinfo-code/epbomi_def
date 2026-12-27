"""Ajoute au menu « Gestion Patrimoine » les quatre sous-menus du module Inventaires :
Matériel, Stock de référence, Inventaires avant activité, Inventaires après activité.

Les menus sont des DONNÉES (tables AppInvite_menus / AppInvite_sousmenu) : la migration ne
dépend pas des identifiants (get_or_create sur le menu et sur l'URL) et ne fait rien si le menu
n'existe pas (base vierge). Ajoutez alors les sous-menus avec le bloc SQL de
« Script insertion menu et sous-menu.txt » ou depuis l'administration Django.

AUCUN droit n'est accordé automatiquement aux profils paramétrables (Utilisateur financier,
Gestionnaire patrimoine...) : l'administrateur coche ce qu'il veut dans « Droits par profil ».
Admin église et Utilisateur ont déjà tous les droits.
"""
from django.core.management.color import no_style
from django.db import migrations

SOUS_MENUS = (
    ("Matériel", "/inventaires/materiels/", 11),
    ("Stock de référence", "/inventaires/base/", 12),
    ("Inventaires avant activité", "/inventaires/avant/", 13),
    ("Inventaires après activité", "/inventaires/apres/", 14),
)


def ajouter(apps, schema_editor):
    Menus = apps.get_model('AppInvite', 'Menus')
    SousMenu = apps.get_model('AppInvite', 'SousMenu')
    for sql in schema_editor.connection.ops.sequence_reset_sql(no_style(), [SousMenu]):
        schema_editor.execute(sql)
    menu = Menus.objects.filter(nom__iexact='Gestion Patrimoine').order_by('ordre', 'pk').first()
    if menu is None:
        # Repli : le menu qui porte déjà « Prix de location » (module patrimoine).
        voisin = SousMenu.objects.filter(url='/finance/prix-location/').select_related('menu').first()
        menu = voisin.menu if voisin else None
    if menu is None:
        return
    for nom, url, ordre in SOUS_MENUS:
        SousMenu.objects.get_or_create(
            menu=menu, url=url, defaults={'nom': nom, 'ordre': ordre, 'actif': True},
        )


def retirer(apps, schema_editor):
    SousMenu = apps.get_model('AppInvite', 'SousMenu')
    SousMenu.objects.filter(url__in=[u for _, u, _ in SOUS_MENUS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0059_inventaires_materiel'),
    ]

    operations = [
        migrations.RunPython(ajouter, retirer),
    ]
