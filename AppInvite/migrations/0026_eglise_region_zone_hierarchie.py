import AppInvite.models
from django.db import migrations, models


def aligner_region_sur_zone(apps, schema_editor):
    """Données existantes : zone renseignée mais région absente ou
    différente de la région de la zone -> on reprend la région de la zone,
    pour que chaque église soit traçable jusqu'au type de champ."""
    Eglise = apps.get_model('AppInvite', 'Eglise')
    db = schema_editor.connection.alias
    for eglise in Eglise.objects.using(db).filter(NomZone__isnull=False).select_related('NomZone').iterator():
        if eglise.NomRegion_id != eglise.NomZone.nom_region_id:
            Eglise.objects.using(db).filter(pk=eglise.pk).update(NomRegion_id=eglise.NomZone.nom_region_id)


def _facultatif(model, name, label, max_length, phone=False):
    kwargs = dict(max_length=max_length, blank=True, null=True, verbose_name=label)
    if phone:
        kwargs['validators'] = [AppInvite.models.validate_phone_max_digits]
    return migrations.AlterField(model_name=model, name=name, field=models.CharField(**kwargs))


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0025_remove_eglise_champsmission'),
    ]

    operations = [
        # Responsables / contacts de la hiérarchie : facultatifs (comme dans models.py)
        _facultatif('typechampsmission', 'ResponsableTypeChamp', 'Responsable du champ', 50),
        _facultatif('typechampsmission', 'ContactResponsableTypeChamps', 'Contact du responsable', 20, True),
        _facultatif('champsmission', 'ResponsableChamp', 'Responsable du champ', 50),
        _facultatif('champsmission', 'ContactResponsableChamps', 'Contact du responsable', 20, True),
        _facultatif('stationchampsmission', 'ResponsableStation', 'Responsable de la station', 50),
        _facultatif('stationchampsmission', 'ContactResponsableStation', 'Contact du responsable', 20, True),
        _facultatif('regionchampsmission', 'ResponsableRegion', 'Responsable de la région', 50),
        _facultatif('regionchampsmission', 'ContactResponsableRegion', 'Contact du responsable', 20, True),
        _facultatif('zonechampsmission', 'ResponsableZone', 'Responsable de la zone', 50),
        _facultatif('zonechampsmission', 'ContactResponsableZone', 'Contact du responsable', 20, True),
        migrations.AlterField(
            model_name='eglise',
            name='station_champ',
            field=models.CharField(blank=True, max_length=50, null=True, verbose_name='Station du champ (obsolète)'),
        ),
        migrations.RunPython(aligner_region_sur_zone, migrations.RunPython.noop),
    ]
