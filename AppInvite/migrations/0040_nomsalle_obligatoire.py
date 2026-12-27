"""Étape 3/3 : la salle (clé étrangère vers PrixlocationdeBase) devient obligatoire et
l'ancien texte « NomSalleTexte » est supprimé (il a été repris à l'étape 2)."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0039_reprise_prix_location'),
    ]

    operations = [
        migrations.AlterField(
            model_name='reservationsalle',
            name='NomSalle',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='reservations', to='AppInvite.prixlocationdebase', verbose_name='Salle réservée'),
        ),
        # Valeur par défaut avant suppression : permet d'annuler la migration sur une table remplie.
        migrations.AlterField(
            model_name='reservationsalle',
            name='NomSalleTexte',
            field=models.CharField(blank=True, default='', max_length=100),
        ),
        migrations.RemoveField(
            model_name='reservationsalle',
            name='NomSalleTexte',
        ),
    ]
