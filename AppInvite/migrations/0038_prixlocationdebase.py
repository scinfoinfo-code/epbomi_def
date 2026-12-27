"""Prix de location de base (par église, salle et nature de programme) et lien des réservations.

Étape 1/3 de la mise en place de PrixlocationdeBase :
  * crée la table PRIX_LOCATIONS ;
  * ajoute aux réservations le prix à l'heure et les heures totales (calculés) ;
  * renomme l'ancien texte « NomSalle » en « NomSalleTexte » (conservé le temps de la
    reprise des données, supprimé à l'étape 3) et crée la nouvelle clé étrangère NomSalle
    (provisoirement facultative).
Les étapes 2 (reprise des données) et 3 (clé obligatoire) sont des migrations séparées :
PostgreSQL refuse de modifier une table dont des lignes viennent d'être mises à jour dans la
même transaction.
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0037_droits_par_role_donnees'),
    ]

    operations = [
        migrations.CreateModel(
            name='PrixlocationdeBase',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('NomSalle', models.CharField(max_length=100, verbose_name='Salle')),
                ('NatureProgramme', models.CharField(max_length=200, verbose_name='Nature du programme')),
                ('PrixLocation_heure', models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name='Prix / heure')),
                ('enregistre_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Enregistré par')),
                ('modif_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Modifié par')),
                ('date_creation', models.DateTimeField(auto_now_add=True, null=True)),
                ('modifie_le', models.DateTimeField(auto_now=True, null=True)),
                ('eglise', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='prix_locations', to='AppInvite.eglise', verbose_name='Église')),
            ],
            options={
                'verbose_name': 'Prix de location',
                'verbose_name_plural': 'Prix de locations',
                'db_table': 'PRIX_LOCATIONS',
                'ordering': ['eglise', 'NomSalle', 'NatureProgramme'],
                'unique_together': {('eglise', 'NomSalle', 'NatureProgramme')},
            },
        ),
        migrations.AddField(
            model_name='reservationsalle',
            name='PrixHeure',
            field=models.DecimalField(decimal_places=2, default=0, editable=False, max_digits=14, verbose_name="Prix à l'heure"),
        ),
        migrations.AddField(
            model_name='reservationsalle',
            name='HeuresTotales',
            field=models.DecimalField(decimal_places=2, default=0, editable=False, max_digits=8, verbose_name='Heures totales'),
        ),
        migrations.AlterField(
            model_name='reservationsalle',
            name='PrixLocation',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name='Montant total à payer'),
        ),
        migrations.RenameField(
            model_name='reservationsalle',
            old_name='NomSalle',
            new_name='NomSalleTexte',
        ),
        migrations.AddField(
            model_name='reservationsalle',
            name='NomSalle',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='reservations', to='AppInvite.prixlocationdebase', verbose_name='Salle réservée'),
        ),
    ]
