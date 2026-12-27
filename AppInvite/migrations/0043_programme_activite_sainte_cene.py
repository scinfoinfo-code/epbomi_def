# Generated for ProgrammeActivite and SainteCene.
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ('AppInvite', '0042_alter_autorisationrole_role_alter_profil_role'),
    ]

    operations = [
        migrations.CreateModel(
            name='ProgrammeActivite',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date_programme', models.DateField(default=django.utils.timezone.now, verbose_name='Date du programme')),
                ('NomCompletOrateur', models.CharField(blank=True, max_length=150, null=True, verbose_name="Nom complet de l'orateur")),
                ('FonctionOrateur', models.CharField(blank=True, max_length=150, null=True, verbose_name="Fonction de l'orateur")),
                ('ThemeTraite', models.CharField(blank=True, max_length=200, null=True, verbose_name='Thème traité')),
                ('RefBiblique', models.CharField(blank=True, max_length=200, null=True, verbose_name='Référence biblique')),
                ('ResumeMessage', models.TextField(blank=True, null=True, verbose_name='Résumé du message')),
                ('enregistre_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Enregistré par')),
                ('modif_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Modifié par')),
                ('date_creation', models.DateTimeField(auto_now_add=True)),
                ('modifie_le', models.DateTimeField(auto_now=True)),
                ('eglise', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='programmes_activites', to='AppInvite.eglise', verbose_name='Église')),
            ],
            options={
                'db_table': 'PROGRAMMES_ACTIVITES',
                'verbose_name': "Programme d'activité",
                'verbose_name_plural': "Programmes d'activités",
                'ordering': ['-date_programme', '-id'],
            },
        ),
        migrations.CreateModel(
            name='SainteCene',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('DateSainteCene', models.DateField(default=django.utils.timezone.now, verbose_name='Date de la Sainte Cène')),
                ('NbreSaintCene', models.PositiveIntegerField(default=0, verbose_name='Nombre de Saintes Cènes')),
                ('NbreHommesSaintecenePri', models.PositiveIntegerField(default=0, verbose_name="Nombre d'hommes participant à la Sainte Cène")),
                ('NbreFemmesSaintecenePri', models.PositiveIntegerField(default=0, verbose_name='Nombre de femmes participant à la Sainte Cène')),
                ('NbreTotalSaintecenePri', models.PositiveIntegerField(default=0, verbose_name='Nombre total de participants à la Sainte Cène')),
                ('enregistre_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Enregistré par')),
                ('date_creation', models.DateTimeField(auto_now_add=True)),
                ('eglise', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='sainte_cènes', to='AppInvite.eglise', verbose_name='Église')),
            ],
            options={
                'db_table': 'SAINTE_CENE',
                'verbose_name': 'Sainte Cène',
                'verbose_name_plural': 'Saintes Cènes',
                'ordering': ['-DateSainteCene', '-id'],
            },
        ),
    ]
