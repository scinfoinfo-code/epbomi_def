"""Crée la table CULTES (modèle Culte) et ajoute le sous-menu « Cultes » (/cultes/).

Le sous-menu est une DONNÉE (table AppInvite_sousmenu) : la migration ne dépend pas des
identifiants (get_or_create sur le menu et sur l'URL) et ne fait rien si le menu n'existe
pas (base vierge). Ajoutez alors le sous-menu avec le bloc SQL de
« Script insertion menu et sous-menu.txt » ou depuis l'administration Django.

AUCUN droit n'est accordé automatiquement aux profils paramétrables : l'administrateur
coche ce qu'il veut dans « Droits par profil ». Admin église et Utilisateur ont déjà tous
les droits.
"""
import django.db.models.deletion
from django.core.management.color import no_style
from django.db import migrations, models

NOM, URL, ORDRE = "Cultes", "/cultes/", 10


def ajouter_sous_menu(apps, schema_editor):
    SousMenu = apps.get_model('AppInvite', 'SousMenu')
    for sql in schema_editor.connection.ops.sequence_reset_sql(no_style(), [SousMenu]):
        schema_editor.execute(sql)
    # Même menu que « Activité » (/programmes-activites/) : « Evènements ».
    voisin = SousMenu.objects.filter(url='/programmes-activites/').select_related('menu').first()
    if voisin is None:
        voisin = SousMenu.objects.filter(url='/saintes-cenes/').select_related('menu').first()
    if voisin is None:
        return
    SousMenu.objects.get_or_create(
        menu=voisin.menu, url=URL, defaults={'nom': NOM, 'ordre': ORDRE, 'actif': True},
    )


def retirer_sous_menu(apps, schema_editor):
    SousMenu = apps.get_model('AppInvite', 'SousMenu')
    SousMenu.objects.filter(url=URL).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0062_session_bapteme_promotion'),
    ]

    operations = [
        migrations.CreateModel(
            name='Culte',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date_Culte', models.DateField(verbose_name='Date du culte')),
                ('NomCompletOrateurCulte', models.CharField(blank=True, max_length=150, null=True, verbose_name="Nom complet de l'orateur")),
                ('FonctionOrateurCulte', models.CharField(blank=True, max_length=150, null=True, verbose_name="Fonction de l'orateur")),
                ('ThemeTraiteCulte', models.CharField(blank=True, max_length=200, null=True, verbose_name='Thème traité')),
                ('RefBibliqueCulte', models.TextField(blank=True, null=True, verbose_name='Référence biblique')),
                ('ResumeMessageCulte', models.TextField(blank=True, null=True, verbose_name='Résumé du message')),
                ('enregistre_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Enregistré par')),
                ('modif_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Modifié par')),
                ('date_creation', models.DateTimeField(auto_now_add=True)),
                ('modifie_le', models.DateTimeField(auto_now=True)),
                ('eglise', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='cultes', to='AppInvite.eglise', verbose_name='Église')),
            ],
            options={
                'verbose_name': 'Culte',
                'verbose_name_plural': 'Cultes',
                'db_table': 'CULTES',
                'ordering': ['-date_Culte', '-id'],
            },
        ),
        migrations.RunPython(ajouter_sous_menu, retirer_sous_menu),
    ]
