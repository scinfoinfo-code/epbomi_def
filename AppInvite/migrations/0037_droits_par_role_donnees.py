"""Alimente les droits par profil à partir des règles qui existaient jusqu'ici.

  * Utilisateur église / ministère / financier, Admin financier : reprise des règles qui
    étaient écrites en dur dans permissions.py (voir migrations/_droits_historiques.py) ;
  * Formateur NC et Gestionnaire patrimoine (jusqu'ici sans restriction) : tous les droits,
    pour ne rien casser ; à réduire ensuite dans « Droits par profil » ;
  * Opérateur église : UNION des anciennes autorisations accordées à chacun de ses
    opérateurs (ancien système par utilisateur, table AutorisationSousMenu, conservée).
    À vérifier dans « Droits par profil » : un opérateur qui avait moins de droits que
    cette union en aura désormais autant.

Reprise d'une éventuelle version « droits par église » (table AppInvite_droitprofil créée par
une ancienne migration 0036_droits_par_profil) : pour chaque profil, UNION des droits cochés
dans les grilles des églises, car les droits ne dépendent plus de l'église. La table d'origine
n'est pas supprimée.

N'écrase rien : relancer cette migration ou la commande « initialiser_droits_roles » ne
modifie pas les droits déjà réglés. Annulation : vide la table des droits par profil.
"""
from django.db import migrations

from AppInvite.migrations._droits_historiques import appliquer_droits_par_defaut


def _reprendre_grilles_par_eglise(schema_editor, AutorisationRole):
    """Fusionne (union) les anciennes grilles par église dans les droits par profil."""
    connexion = schema_editor.connection
    table = 'AppInvite_droitprofil'
    if table not in connexion.introspection.table_names():
        return
    with connexion.cursor() as curseur:
        curseur.execute(
            'SELECT role, sous_menu_id, peut_lire, peut_creer, peut_modifier FROM "%s"' % table)
        lignes = curseur.fetchall()
    for role, sous_menu_id, lire, creer, modifier in lignes:
        if not (lire or creer or modifier):
            continue
        droit, _ = AutorisationRole.objects.get_or_create(role=role, sous_menu_id=sous_menu_id)
        droit.peut_lire = droit.peut_lire or bool(lire or creer or modifier)
        droit.peut_creer = droit.peut_creer or bool(creer)
        droit.peut_modifier = droit.peut_modifier or bool(modifier)
        droit.peut_supprimer = droit.peut_supprimer or bool(modifier)
        droit.save()


def alimenter(apps, schema_editor):
    AutorisationRole = apps.get_model('AppInvite', 'AutorisationRole')
    appliquer_droits_par_defaut(
        apps.get_model('AppInvite', 'SousMenu'),
        AutorisationRole,
        apps.get_model('AppInvite', 'AutorisationSousMenu'),
    )
    _reprendre_grilles_par_eglise(schema_editor, AutorisationRole)


def vider(apps, schema_editor):
    apps.get_model('AppInvite', 'AutorisationRole').objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0036_droits_par_role'),
    ]

    operations = [
        migrations.RunPython(alimenter, vider),
    ]
