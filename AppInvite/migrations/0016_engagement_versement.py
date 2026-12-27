"""Module Finance : engagements (promesses de don) et leurs versements.

- Engagement : mêmes propriétés qu'un mouvement de trésorerie, plus le montant
  fixé de l'engagement et le reste à verser (qui diminue à chaque versement).
- VersementEngagement : chaque versement est déversé dans la trésorerie
  (ligne « entrée » liée par `mouvement`).
"""
import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0015_promotion_en_tete_discipolat'),
    ]

    operations = [
        migrations.CreateModel(
            name='Engagement',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.DateField(default=django.utils.timezone.now, verbose_name="Date de l'engagement")),
                ('libelle', models.CharField(max_length=200, verbose_name='Libellé')),
                ('engage_par', models.CharField(blank=True, default='Aucun', max_length=150, null=True, verbose_name='Personne ou groupe engagé')),
                ('montant_engagement', models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name="Montant de l'engagement")),
                ('reste_a_verser', models.DecimalField(decimal_places=2, default=0, editable=False, max_digits=14, verbose_name='Reste à verser')),
                ('piece_justificative', models.FileField(blank=True, null=True, upload_to='finance/engagements/', verbose_name='Pièce justificative')),
                ('observation', models.CharField(blank=True, default='Aucun', max_length=250, null=True)),
                ('enregistre_par', models.CharField(blank=True, default='Aucun', max_length=100, verbose_name='Enregistré par')),
                ('modif_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Modifié par')),
                ('date_creation', models.DateTimeField(auto_now_add=True)),
                ('modifie_le', models.DateTimeField(auto_now=True)),
                ('eglise', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='engagements', to='AppInvite.eglise', verbose_name='Église')),
                ('type_entree', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='engagements', to='AppInvite.typeentree', verbose_name="Type d'entrée")),
            ],
            options={
                'verbose_name': 'Engagement',
                'verbose_name_plural': 'Engagements',
                'db_table': 'ENGAGEMENTS',
                'ordering': ['-date', '-id'],
            },
        ),
        migrations.CreateModel(
            name='VersementEngagement',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.DateField(default=django.utils.timezone.now, verbose_name='Date du versement')),
                ('montant', models.DecimalField(decimal_places=2, max_digits=14, verbose_name='Montant versé')),
                ('observation', models.CharField(blank=True, default='Aucun', max_length=250, null=True)),
                ('enregistre_par', models.CharField(blank=True, default='Aucun', max_length=100, verbose_name='Enregistré par')),
                ('modif_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Modifié par')),
                ('date_creation', models.DateTimeField(auto_now_add=True)),
                ('modifie_le', models.DateTimeField(auto_now=True)),
                ('engagement', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='versements', to='AppInvite.engagement', verbose_name='Engagement')),
                ('mouvement', models.OneToOneField(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='versement_engagement', to='AppInvite.tresorerie', verbose_name='Mouvement de trésorerie généré')),
            ],
            options={
                'verbose_name': "Versement d'engagement",
                'verbose_name_plural': "Versements d'engagements",
                'db_table': 'ENGAGEMENTS_VERSEMENTS',
                'ordering': ['-date', '-id'],
            },
        ),
    ]
