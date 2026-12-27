"""Index (église, date du programme) sur INVITES.

Les listes d'invités, la synthèse « parcours spirituel » et les rapports filtrent
tous par église ET par période (date_programme) : sans cet index PostgreSQL lit
toute la table INVITES à chaque affichage. Les tables Baptise / CoursBapteme /
Discipolat héritent de Invite : elles en profitent aussi (jointure sur INVITES).
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0019_index_recherche_trigramme'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='invite',
            index=models.Index(fields=['eglise', 'date_programme'], name='inv_eglise_dateprog_idx'),
        ),
    ]
