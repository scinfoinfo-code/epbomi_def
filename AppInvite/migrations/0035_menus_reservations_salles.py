"""Ajoute au menu « Finance » les deux entrées de la réservation de salles.

Les menus sont des DONNÉES (tables AppInvite_menus / AppInvite_sousmenu), pas du
code : cette migration les ajoute sans dépendre des identifiants (get_or_create
sur le nom du menu et sur l'URL). Si le menu « Finance » n'existe pas encore
(base vierge), rien n'est créé : ajoutez alors les sous-menus depuis
l'administration Django (voir LISEZMOI_RESERVATIONS_SALLES.txt).
"""
from django.db import migrations
from django.core.management.color import no_style

SOUS_MENUS = (
    ("Réservations de salles", "/finance/reservations/", 8),
    ("Récapitulatif des salles", "/finance/reservations/recapitulatif/", 9),
)


def ajouter(apps, schema_editor):
    Menus = apps.get_model('AppInvite', 'Menus')
    SousMenu = apps.get_model('AppInvite', 'SousMenu')
    for sql in schema_editor.connection.ops.sequence_reset_sql(no_style(), [SousMenu]):
        schema_editor.execute(sql)
    menu = Menus.objects.filter(nom__iexact='Finance').order_by('ordre', 'pk').first()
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
        ('AppInvite', '0034_reservations_salles'),
    ]

    operations = [
        migrations.RunPython(ajouter, retirer),
    ]
