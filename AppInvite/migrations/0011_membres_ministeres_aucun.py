import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models
from django.db.models import Q

from AppInvite.aucun import VALEUR_VIDE, champs_concernes


def relier_membres_aux_invites(apps, schema_editor):
    """Les membres déjà créés depuis un baptisé reçoivent leur invité d'origine
    (évite les doublons quand un cours est terminé)."""
    Baptise = apps.get_model('AppInvite', 'Baptise')
    Membre = apps.get_model('AppInvite', 'Membre')
    for baptise_id, membre_id in Baptise.objects.filter(membre__isnull=False).values_list('pk', 'membre_id'):
        Membre.objects.filter(pk=membre_id, invite_source__isnull=True).update(invite_source_id=baptise_id)


def aucun_pour_les_anciens_vides(apps, schema_editor):
    """« None » -> « Aucun » : les champs texte libres vides des anciens
    enregistrements (NULL ou chaîne vide) reçoivent « Aucun »."""
    for modele in apps.get_app_config('AppInvite').get_models():
        for champ in champs_concernes(modele):
            filtre = Q(**{champ.name + '__isnull': True}) | Q(**{champ.name: ''})
            modele._default_manager.filter(filtre).update(**{champ.name: VALEUR_VIDE})


class Migration(migrations.Migration):
    """Membres issus du parcours + historique des affectations aux ministères."""

    dependencies = [
        ('AppInvite', '0010_sessions_cours_bapteme_discipolat'),
    ]

    operations = [
        migrations.AddField(
            model_name='membre',
            name='invite_source',
            field=models.OneToOneField(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name='membre_issu', to='AppInvite.invite', verbose_name="Invité d'origine"),
        ),
        migrations.CreateModel(
            name='MembreMinistere',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ministere_libelle', models.CharField(max_length=300, verbose_name='Ministère (libellé)')),
                ('ministere_abrege', models.CharField(blank=True, default='', max_length=50)),
                ('date_debut', models.DateField(default=django.utils.timezone.now, verbose_name="Date d'affectation")),
                ('date_fin', models.DateField(blank=True, null=True, verbose_name="Fin d'affectation")),
                ('enregistre_par', models.CharField(blank=True, default='', max_length=100)),
                ('date_creation', models.DateTimeField(auto_now_add=True)),
                ('eglise', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='AppInvite.eglise')),
                ('membre', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='affectations_ministere', to='AppInvite.membre')),
                ('ministere', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='affectations_membres', to='AppInvite.ministeredepartement', verbose_name='Ministère')),
            ],
            options={
                'verbose_name': 'Affectation de membre à un ministère',
                'verbose_name_plural': 'Affectations de membres aux ministères',
                'db_table': 'MEMBRES_MINISTERES',
                'ordering': ['-date_debut', '-id'],
            },
        ),
        migrations.RunPython(relier_membres_aux_invites, migrations.RunPython.noop),
        migrations.RunPython(aucun_pour_les_anciens_vides, migrations.RunPython.noop),
    ]
