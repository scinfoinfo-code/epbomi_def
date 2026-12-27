"""Baptême en structure PÈRE / FILS + propriété « promotion » du discipolat.

- Nouveau père SessionBapteme (cérémonie de baptême) ; Baptise.session_bapteme en est le fils.
- Discipolat.promotion.
- Reprise des données : les baptisés existants (sans baptême père) sont regroupés
  dans un baptême créé automatiquement par (église, cours de baptême suivi, date de baptême),
  afin qu'ils restent visibles dans la nouvelle liste.
"""
import django.db.models.deletion
from django.db import migrations, models


def regrouper_baptises_existants(apps, schema_editor):
    Baptise = apps.get_model('AppInvite', 'Baptise')
    SessionBapteme = apps.get_model('AppInvite', 'SessionBapteme')
    CoursBapteme = apps.get_model('AppInvite', 'CoursBapteme')
    SessionCoursBapteme = apps.get_model('AppInvite', 'SessionCoursBapteme')
    groupes = {}
    for b in Baptise.objects.filter(session_bapteme__isnull=True):
        cours = CoursBapteme.objects.filter(pk=b.cours_bapteme_id).first()
        session_cours = SessionCoursBapteme.objects.filter(pk=cours.session_cours_id).first() if cours and cours.session_cours_id else None
        cle = (b.eglise_id, session_cours.pk if session_cours else None, b.date_bapteme)
        groupes.setdefault(cle, (session_cours, []))[1].append(b)
    for (eglise_id, _, date_bapteme), (session_cours, baptises) in groupes.items():
        jour = date_bapteme
        if jour is None:
            from django.utils import timezone
            jour = timezone.now().date()
        suffixe = f" - {session_cours.libelle}" if session_cours else ""
        session = SessionBapteme.objects.create(
            eglise_id=eglise_id,
            libelle=f"Baptême du {jour.strftime('%d/%m/%Y')}{suffixe}"[:150],
            date_debut=jour, date_fin=jour,
            pasteur_departement='Aucun', responsable_cours='Aucun',
            statut='TERMINE', cree_par='Reprise des données',
            lieu_bapteme=(baptises[0].lieu_bapteme or 'Aucun'),
            officiant=(baptises[0].officiant or 'Aucun'),
        )
        Baptise.objects.filter(pk__in=[b.pk for b in baptises]).update(session_bapteme=session)


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0013_tresorerie_type_entree_type_sortie'),
    ]

    operations = [
        migrations.CreateModel(
            name='SessionBapteme',
            fields=[
                ('idsession', models.BigAutoField(primary_key=True, serialize=False)),
                ('libelle', models.CharField(max_length=150, verbose_name='Libellé')),
                ('date_debut', models.DateField(verbose_name='Date de début')),
                ('date_fin', models.DateField(verbose_name='Date de fin')),
                ('pasteur_departement', models.CharField(max_length=150, verbose_name='Pasteur du département')),
                ('responsable_cours', models.CharField(max_length=150, verbose_name='Responsable du cours')),
                ('statut', models.CharField(choices=[('PLANIFIE', 'Planifié'), ('EN_COURS', 'En cours'), ('TERMINE', 'Terminé'), ('ANNULE', 'Annulé')], default='PLANIFIE', max_length=20, verbose_name='Statut')),
                ('cree_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Créé par')),
                ('cree_le', models.DateTimeField(blank=True, null=True, verbose_name='Créé le')),
                ('modif_par', models.CharField(blank=True, default='', max_length=100, verbose_name='Modifié par')),
                ('modifie_le', models.DateTimeField(blank=True, null=True, verbose_name='Modifié le')),
                ('lieu_bapteme', models.CharField(blank=True, default='Aucun', max_length=150, null=True, verbose_name='Lieu du baptême')),
                ('officiant', models.CharField(blank=True, default='Aucun', max_length=150, null=True, verbose_name='Officiant (pasteur)')),
                ('eglise', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='sessions_%(class)s', to='AppInvite.eglise')),
            ],
            options={
                'verbose_name': 'Baptême',
                'verbose_name_plural': 'Baptêmes',
                'db_table': 'SESSIONS_BAPTEME',
            },
        ),
        migrations.AddField(
            model_name='baptise',
            name='session_bapteme',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='inscrits', to='AppInvite.sessionbapteme', verbose_name='Baptême'),
        ),
        migrations.AddField(
            model_name='discipolat',
            name='promotion',
            field=models.CharField(blank=True, default='Aucun', max_length=100, null=True, verbose_name='Promotion'),
        ),
        migrations.RunPython(regrouper_baptises_existants, migrations.RunPython.noop),
    ]
