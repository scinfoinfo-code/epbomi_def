"""Engagements collectifs : un engagement (père) a plusieurs personnes inscrites (fils).

- Engagement : date -> date_engagement, libelle -> libelle_engag,
  montant_engagement -> montant_global, + objectif_engag ; disparaissent
  engage_par et reste_a_verser (désormais calculé).
- Nouveau : PersonneInscriteEngag (montant promis, cumul versé, statut) et
  VersementPersonneEngag (un versement = une ligne de trésorerie).
- Reprise des données : chaque ancien engagement devient UNE personne inscrite
  (nom = ancien « engagé par », montant promis = ancien montant) et ses
  anciens versements sont rattachés à cette personne, avec leur ligne de
  trésorerie d'origine (aucun montant de caisse n'est modifié).
"""
import re
from decimal import Decimal

import AppInvite.models
import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


def reprendre_anciens_engagements(apps, schema_editor):
    Engagement = apps.get_model('AppInvite', 'Engagement')
    Ancien = apps.get_model('AppInvite', 'VersementEngagement')
    Personne = apps.get_model('AppInvite', 'PersonneInscriteEngag')
    Versement = apps.get_model('AppInvite', 'VersementPersonneEngag')

    for engagement in Engagement.objects.all():
        nom = re.sub(r'\s+', ' ', (engagement.engage_par or '')).strip()
        if not nom or nom.lower() == 'aucun':
            nom = "NON RENSEIGNÉ"
        nom = nom.upper()
        anciens = list(Ancien.objects.filter(engagement=engagement).order_by('date', 'pk'))
        total = sum((a.montant for a in anciens), Decimal('0'))
        dernier = anciens[-1] if anciens else None
        if total <= 0:
            statut = 'Non payé'
        elif total >= engagement.montant_global:
            statut = 'Soldé'
        else:
            statut = 'Non Soldé'
        personne = Personne.objects.create(
            engagement=engagement, nom_pie=nom, prenom_pie='', nom_complet_pie=nom,
            telephone_pie='', montant_pers_engag=engagement.montant_global,
            date_versement=dernier.date if dernier else None,
            montant_verse=dernier.montant if dernier else 0,
            montant_total_verse=total, statut_engag=statut,
            enregistre_par=engagement.enregistre_par or 'Aucun',
            modif_par=engagement.modif_par or '',
        )
        for a in anciens:
            mouvement_id = a.mouvement_id
            # Libère la ligne de trésorerie (relation 1-1) avant de la rattacher au nouveau versement.
            Ancien.objects.filter(pk=a.pk).update(mouvement=None)
            Versement.objects.create(
                personne=personne, date=a.date, montant=a.montant, observation=a.observation,
                mouvement_id=mouvement_id, enregistre_par=a.enregistre_par, modif_par=a.modif_par,
            )


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0016_engagement_versement'),
    ]

    operations = [
        # --- Engagement (père) ------------------------------------------------
        migrations.AlterModelOptions(
            name='engagement',
            options={'ordering': ['-date_engagement', '-id'], 'verbose_name': 'Engagement',
                     'verbose_name_plural': 'Engagements'},
        ),
        migrations.RenameField('engagement', 'date', 'date_engagement'),
        migrations.RenameField('engagement', 'libelle', 'libelle_engag'),
        migrations.RenameField('engagement', 'montant_engagement', 'montant_global'),
        migrations.AddField(
            model_name='engagement', name='objectif_engag',
            field=models.CharField(blank=True, default='Aucun', max_length=200, verbose_name="Objectif de l'engagement"),
        ),
        migrations.AlterField(
            model_name='engagement', name='montant_global',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name='Montant global'),
        ),
        # --- Personne inscrite (fils) ----------------------------------------
        migrations.CreateModel(
            name='PersonneInscriteEngag',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nom_pie', models.CharField(max_length=100, verbose_name='Nom')),
                ('prenom_pie', models.CharField(blank=True, default='', max_length=150, verbose_name='Prénoms')),
                ('nom_complet_pie', models.CharField(db_index=True, editable=False, max_length=255, verbose_name='Nom complet')),
                ('telephone_pie', models.CharField(blank=True, default='', max_length=20, validators=[AppInvite.models.validate_optional_phone], verbose_name='Téléphone')),
                ('montant_pers_engag', models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name='Montant engagé par la personne')),
                ('date_versement', models.DateField(blank=True, editable=False, null=True, verbose_name='Date du dernier versement')),
                ('montant_verse', models.DecimalField(decimal_places=2, default=0, editable=False, max_digits=14, verbose_name='Dernier montant versé')),
                ('montant_total_verse', models.DecimalField(decimal_places=2, default=0, editable=False, max_digits=14, verbose_name='Montant total versé')),
                ('statut_engag', models.CharField(choices=[('Soldé', 'Soldé'), ('Non Soldé', 'Non Soldé'), ('Non payé', 'Non payé')], default='Non payé', editable=False, max_length=20, verbose_name='Statut')),
                ('enregistre_par', models.CharField(blank=True, default='Aucun', max_length=100, verbose_name='Enregistré par')),
                ('modif_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Modifié par')),
                ('date_creation', models.DateTimeField(auto_now_add=True)),
                ('modifie_le', models.DateTimeField(auto_now=True)),
                ('engagement', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='personnes', to='AppInvite.engagement', verbose_name='Engagement')),
            ],
            options={
                'verbose_name': 'Personne inscrite à un engagement',
                'verbose_name_plural': 'Personnes inscrites aux engagements',
                'db_table': 'ENGAGEMENTS_PERSONNES',
                'ordering': ['nom_complet_pie', 'id'],
            },
        ),
        # L'ancien versement libère le nom « versement_engagement » (relation 1-1 vers la trésorerie).
        migrations.AlterField(
            model_name='versementengagement', name='mouvement',
            field=models.OneToOneField(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='ancien_versement_engagement', to='AppInvite.tresorerie', verbose_name='Mouvement de trésorerie généré'),
        ),
        migrations.CreateModel(
            name='VersementPersonneEngag',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.DateField(default=django.utils.timezone.now, verbose_name='Date du versement')),
                ('montant', models.DecimalField(decimal_places=2, max_digits=14, verbose_name='Montant versé')),
                ('observation', models.CharField(blank=True, default='Aucun', max_length=250, null=True)),
                ('enregistre_par', models.CharField(blank=True, default='Aucun', max_length=100, verbose_name='Enregistré par')),
                ('modif_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Modifié par')),
                ('date_creation', models.DateTimeField(auto_now_add=True)),
                ('modifie_le', models.DateTimeField(auto_now=True)),
                ('mouvement', models.OneToOneField(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='versement_engagement', to='AppInvite.tresorerie', verbose_name='Mouvement de trésorerie généré')),
                ('personne', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='versements', to='AppInvite.personneinscriteengag', verbose_name='Personne inscrite')),
            ],
            options={
                'verbose_name': "Versement d'une personne inscrite",
                'verbose_name_plural': 'Versements des personnes inscrites',
                'db_table': 'ENGAGEMENTS_PERSONNES_VERSEMENTS',
                'ordering': ['-date', '-id'],
            },
        ),
        # --- Reprise des données puis nettoyage ------------------------------
        migrations.RunPython(reprendre_anciens_engagements, migrations.RunPython.noop),
        migrations.DeleteModel(name='VersementEngagement'),
        migrations.RemoveField(model_name='engagement', name='engage_par'),
        migrations.RemoveField(model_name='engagement', name='reste_a_verser'),
    ]
