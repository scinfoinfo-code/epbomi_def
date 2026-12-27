"""La promotion passe de l'inscrit (Discipolat) à l'en-tête du cours (SessionDiscipolat).

Reprise des données : la promotion d'un cours est celle de ses inscrits
(la première valeur renseignée, autre que « Aucun »).
"""
from django.db import migrations, models


def remonter_promotion(apps, schema_editor):
    SessionDiscipolat = apps.get_model('AppInvite', 'SessionDiscipolat')
    Discipolat = apps.get_model('AppInvite', 'Discipolat')
    for session in SessionDiscipolat.objects.all():
        valeur = (Discipolat.objects.filter(session_discipolat=session)
                  .exclude(promotion__isnull=True).exclude(promotion='').exclude(promotion='Aucun')
                  .values_list('promotion', flat=True).first())
        if valeur:
            SessionDiscipolat.objects.filter(pk=session.pk).update(promotion=valeur)


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0014_session_bapteme_promotion_discipolat'),
    ]

    operations = [
        migrations.AddField(
            model_name='sessiondiscipolat',
            name='promotion',
            field=models.CharField(blank=True, default='Aucun', max_length=100, null=True, verbose_name='Promotion'),
        ),
        migrations.RunPython(remonter_promotion, migrations.RunPython.noop),
        migrations.RemoveField(model_name='discipolat', name='promotion'),
    ]
