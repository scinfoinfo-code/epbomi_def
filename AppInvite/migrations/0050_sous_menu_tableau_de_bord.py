"""Ajoute le sous-menu « Tableau de bord » (URL /accueil/).

Le tableau de bord devient un sous-menu comme les autres : un profil paramétrable ne
l'ouvre que si « Lire » est coché sur cette ligne dans « Droits par profil ». Sinon il est
envoyé sur son premier sous-menu lisible. Aucun droit n'est accordé automatiquement :
l'administrateur coche ce qu'il veut. Ne fait rien si aucun menu n'existe encore (le
sous-menu pourra être ajouté depuis l'administration Django : URL /accueil/).
"""
from django.core.management.color import no_style
from django.db import migrations

URL = '/accueil/'


def ajouter(apps, schema_editor):
    Menus = apps.get_model('AppInvite', 'Menus')
    SousMenu = apps.get_model('AppInvite', 'SousMenu')
    for sql in schema_editor.connection.ops.sequence_reset_sql(no_style(), [SousMenu]):
        schema_editor.execute(sql)
    if SousMenu.objects.filter(url=URL).exists():
        return
    menu = Menus.objects.filter(actif=True).order_by('ordre', 'pk').first()
    if menu is None:
        return
    SousMenu.objects.create(menu=menu, url=URL, nom='Tableau de bord', ordre=0, actif=True)


def retirer(apps, schema_editor):
    apps.get_model('AppInvite', 'SousMenu').objects.filter(url=URL).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0049_remove_autorisationrole_unique_autorisation_role_sous_menu_and_more'),
    ]

    operations = [
        migrations.RunPython(ajouter, retirer),
    ]
