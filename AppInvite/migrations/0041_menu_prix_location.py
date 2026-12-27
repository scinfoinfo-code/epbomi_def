"""Ajoute au menu « Finance » le sous-menu « Prix de location » (CRUD de PrixlocationdeBase)
et ses droits par défaut. N'écrase aucun droit déjà réglé. Comme la migration 0035, ne fait
rien si le menu « Finance » n'existe pas : ajoutez alors le sous-menu depuis l'administration
Django (Sous menus -> menu Finance, URL /finance/prix-location/)."""
from django.core.management.color import no_style
from django.db import migrations

from AppInvite.migrations._droits_historiques import appliquer_droits_par_defaut

URL = '/finance/prix-location/'


def ajouter(apps, schema_editor):
    Menus = apps.get_model('AppInvite', 'Menus')
    SousMenu = apps.get_model('AppInvite', 'SousMenu')
    for sql in schema_editor.connection.ops.sequence_reset_sql(no_style(), [SousMenu]):
        schema_editor.execute(sql)
    menu = Menus.objects.filter(nom__iexact='Finance').order_by('ordre', 'pk').first()
    if menu is None:
        return
    SousMenu.objects.get_or_create(
        menu=menu, url=URL, defaults={'nom': 'Prix de location', 'ordre': 10, 'actif': True},
    )
    appliquer_droits_par_defaut(
        SousMenu, apps.get_model('AppInvite', 'AutorisationRole'),
        roles=('UTILISATEUR_FINANCIER', 'ADMIN_FINANCIER'),
    )


def retirer(apps, schema_editor):
    apps.get_model('AppInvite', 'SousMenu').objects.filter(url=URL).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0040_nomsalle_obligatoire'),
    ]

    operations = [
        migrations.RunPython(ajouter, retirer),
    ]
