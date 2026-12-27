from datetime import date

import django.db.models.deletion
from django.db import migrations, models

STATUTS = [('PLANIFIE', 'Planifié'), ('EN_COURS', 'En cours'), ('TERMINE', 'Terminé'), ('ANNULE', 'Annulé')]


def _champs_session(related_name):
    return [
        ('idsession', models.BigAutoField(primary_key=True, serialize=False)),
        ('libelle', models.CharField(max_length=150, verbose_name='Libellé')),
        ('date_debut', models.DateField(verbose_name='Date de début')),
        ('date_fin', models.DateField(verbose_name='Date de fin')),
        ('pasteur_departement', models.CharField(max_length=150, verbose_name='Pasteur du département')),
        ('responsable_cours', models.CharField(max_length=150, verbose_name='Responsable du cours')),
        ('statut', models.CharField(choices=STATUTS, default='PLANIFIE', max_length=20, verbose_name='Statut')),
        ('cree_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Créé par')),
        ('cree_le', models.DateTimeField(blank=True, null=True, verbose_name='Créé le')),
        ('modif_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Modifié par')),
        ('modifie_le', models.DateTimeField(blank=True, null=True, verbose_name='Modifié le')),
        ('eglise', models.ForeignKey(
            blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
            related_name=related_name, to='AppInvite.eglise')),
    ]


def _vide(valeur):
    return valeur is None or str(valeur).strip() in ('', 'Aucun', 'None')


def regrouper_anciennes_inscriptions(apps, schema_editor):
    """Les inscriptions déjà enregistrées (sans « père ») sont rattachées à un
    cours créé automatiquement par église et par ancienne valeur « session » /
    « niveau », pour qu'elles restent visibles dans la nouvelle liste."""
    configs = [
        ('CoursBapteme', 'SessionCoursBapteme', 'session_cours', 'session', 'Inscriptions antérieures (baptême)'),
        ('Discipolat', 'SessionDiscipolat', 'session_discipolat', 'niveau', 'Inscriptions antérieures (discipolat)'),
    ]
    for nom_ligne, nom_session, fk, champ_texte, libelle_defaut in configs:
        Ligne = apps.get_model('AppInvite', nom_ligne)
        Session = apps.get_model('AppInvite', nom_session)
        groupes = {}
        for ligne in Ligne.objects.filter(**{fk + '__isnull': True}):
            texte = getattr(ligne, champ_texte, None)
            cle = (ligne.eglise_id, '' if _vide(texte) else str(texte).strip())
            groupes.setdefault(cle, []).append(ligne)
        for (eglise_id, texte), lignes in groupes.items():
            dates = [l.date_inscription for l in lignes if l.date_inscription]
            formateur = next((l.formateur for l in lignes if not _vide(getattr(l, 'formateur', None))), 'Non renseigné')
            session = Session.objects.create(
                eglise_id=eglise_id,
                libelle=texte or libelle_defaut,
                date_debut=min(dates) if dates else date.today(),
                date_fin=max(dates) if dates else date.today(),
                pasteur_departement='Non renseigné',
                responsable_cours=formateur,
                statut='EN_COURS',
                cree_par='migration',
            )
            Ligne.objects.filter(pk__in=[l.pk for l in lignes]).update(**{fk: session.pk})


class Migration(migrations.Migration):
    """Cours de baptême et de discipolat : structure père (cours) / fils
    (invités inscrits), comme une facture et ses lignes de détail."""

    dependencies = [
        ('AppInvite', '0009_pasteur_anciennete_texte'),
    ]

    operations = [
        migrations.CreateModel(
            name='SessionCoursBapteme',
            fields=_champs_session('sessions_sessioncoursbapteme'),
            options={'verbose_name': 'Cours de baptême', 'verbose_name_plural': 'Cours de baptême',
                     'db_table': 'SESSIONS_COURS_BAPTEME'},
        ),
        migrations.CreateModel(
            name='SessionDiscipolat',
            fields=_champs_session('sessions_sessiondiscipolat'),
            options={'verbose_name': 'Cours de discipolat', 'verbose_name_plural': 'Cours de discipolat',
                     'db_table': 'SESSIONS_DISCIPOLAT'},
        ),
        migrations.AddField(
            model_name='coursbapteme',
            name='session_cours',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name='inscrits', to='AppInvite.sessioncoursbapteme',
                verbose_name='Cours de baptême'),
        ),
        migrations.AddField(
            model_name='discipolat',
            name='session_discipolat',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name='inscrits', to='AppInvite.sessiondiscipolat',
                verbose_name='Cours de discipolat'),
        ),
        migrations.RunPython(regrouper_anciennes_inscriptions, migrations.RunPython.noop),
    ]
