"""Module Inventaires : crée les tables MATERIELS, INVENTAIRES et LIGNES_INVENTAIRE.

Les sous-menus sont ajoutés par la migration suivante (0060), séparée pour ne pas mêler
changement de schéma et insertion de données dans la même transaction PostgreSQL.
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0058_prixlocationdebase_unique_climatisation'),
    ]

    operations = [
        migrations.CreateModel(
            name='Materiel',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('code_materiel', models.CharField(blank=True, default='', max_length=30, verbose_name='Code')),
                ('designation', models.CharField(max_length=150, verbose_name='Désignation')),
                ('categorie', models.CharField(blank=True, default='', max_length=100, verbose_name='Catégorie')),
                ('unite', models.CharField(default='Unité', max_length=30, verbose_name='Unité')),
                ('description', models.TextField(blank=True, default='', verbose_name='Description')),
                ('actif', models.BooleanField(default=True, verbose_name='Actif')),
                ('enregistre_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Enregistré par')),
                ('modif_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Modifié par')),
                ('date_creation', models.DateTimeField(auto_now_add=True, null=True)),
                ('modifie_le', models.DateTimeField(auto_now=True, null=True)),
                ('eglise', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='materiels', to='AppInvite.eglise', verbose_name='Église')),
            ],
            options={
                'verbose_name': 'Matériel',
                'verbose_name_plural': 'Matériels',
                'db_table': 'MATERIELS',
                'ordering': ['designation'],
                'constraints': [
                    models.UniqueConstraint(fields=('eglise', 'designation'), name='unique_materiel_eglise_designation'),
                ],
            },
        ),
        migrations.CreateModel(
            name='Inventaire',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('type_inventaire', models.CharField(choices=[('BASE', 'Stock de référence'), ('AVANT', 'Inventaire avant activité'), ('APRES', 'Inventaire après activité')], db_index=True, max_length=10, verbose_name="Type d'inventaire")),
                ('date_inventaire', models.DateField(verbose_name="Date de l'inventaire")),
                ('libelle', models.CharField(max_length=150, verbose_name='Libellé')),
                ('responsable', models.CharField(blank=True, default='', max_length=150, verbose_name="Responsable de l'inventaire")),
                ('observation', models.TextField(blank=True, default='', verbose_name='Observation')),
                ('enregistre_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Enregistré par')),
                ('modif_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Modifié par')),
                ('date_creation', models.DateTimeField(auto_now_add=True, null=True)),
                ('modifie_le', models.DateTimeField(auto_now=True, null=True)),
                ('eglise', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='inventaires', to='AppInvite.eglise', verbose_name='Église')),
                ('evenement', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='inventaires', to='AppInvite.programmeactivite', verbose_name='Événement')),
                ('inventaire_source', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='inventaires_derives', to='AppInvite.inventaire', verbose_name='Inventaire source')),
            ],
            options={
                'verbose_name': 'Inventaire',
                'verbose_name_plural': 'Inventaires',
                'db_table': 'INVENTAIRES',
                'ordering': ['-date_inventaire', '-id'],
                'indexes': [
                    models.Index(fields=['eglise', 'type_inventaire', 'date_inventaire'], name='inv_eglise_type_date_idx'),
                ],
                'constraints': [
                    models.UniqueConstraint(
                        condition=models.Q(('evenement__isnull', False)),
                        fields=('eglise', 'evenement', 'type_inventaire'),
                        name='unique_inventaire_evenement_type',
                    ),
                    models.CheckConstraint(
                        condition=(
                            models.Q(type_inventaire='BASE', evenement__isnull=True)
                            | models.Q(type_inventaire__in=['AVANT', 'APRES'], evenement__isnull=False)
                        ),
                        name='inventaire_evenement_selon_type',
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name='LigneInventaire',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('quantite_reference', models.PositiveIntegerField(default=0, verbose_name='Quantité de référence')),
                ('quantite_constatee', models.PositiveIntegerField(default=0, verbose_name='Quantité constatée')),
                ('etat', models.CharField(choices=[('BON', 'Bon état'), ('USE', 'Usé'), ('ENDOMMAGE', 'Endommagé'), ('HS', 'Hors service')], default='BON', max_length=12, verbose_name='État')),
                ('motif_ecart', models.CharField(blank=True, choices=[('PERTE', 'Perte'), ('CASSE', 'Casse'), ('CONSOMMATION', 'Consommation'), ('AUTRE', 'Autre')], default='', max_length=15, verbose_name="Motif de l'écart")),
                ('observation', models.CharField(blank=True, default='', max_length=255, verbose_name='Observation')),
                ('inventaire', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='lignes', to='AppInvite.inventaire', verbose_name='Inventaire')),
                ('materiel', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='lignes_inventaire', to='AppInvite.materiel', verbose_name='Matériel')),
            ],
            options={
                'verbose_name': "Ligne d'inventaire",
                'verbose_name_plural': "Lignes d'inventaire",
                'db_table': 'LIGNES_INVENTAIRE',
                'ordering': ['materiel__designation', 'id'],
                'constraints': [
                    models.UniqueConstraint(fields=('inventaire', 'materiel'), name='unique_ligne_inventaire_materiel'),
                ],
            },
        ),
    ]
