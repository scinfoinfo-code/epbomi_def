"""Corrige trois noms fautifs, sans perte de données (renommages uniquement).

- Membre.lieu_nias  -> Membre.lieu_naiss   (colonne renommée)
- Membre.crée_le    -> Membre.cree_le      (colonne sans accent, comme les autres modèles)
- table CHORNO_PASTORAL -> CHRONO_PASTORAL

Réversible : « migrate AppInvite 0021 » remet les anciens noms.
"""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0021_chemins_fichiers_membres'),
    ]

    operations = [
        migrations.RenameField(model_name='membre', old_name='lieu_nias', new_name='lieu_naiss'),
        migrations.RenameField(model_name='membre', old_name='crée_le', new_name='cree_le'),
        migrations.AlterModelTable(name='chronopastoral', table='CHRONO_PASTORAL'),
    ]
