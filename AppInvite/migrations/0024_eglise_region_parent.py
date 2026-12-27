from django.db import migrations


def rattacher_eglises_aux_regions(apps, schema_editor):
    Eglise = apps.get_model('AppInvite', 'Eglise')
    RegionChampsMission = apps.get_model('AppInvite', 'RegionChampsMission')
    StationChampsMission = apps.get_model('AppInvite', 'StationChampsMission')
    database = schema_editor.connection.alias

    eglises = Eglise.objects.using(database).filter(
        champsmission__isnull=False,
        NomRegion__isnull=True,
    ).only('pk', 'champsmission_id')

    for eglise in eglises.iterator():
        region = RegionChampsMission.objects.using(database).filter(
            nom_station__nomchampsmission_id=eglise.champsmission_id,
        ).order_by('pk').first()

        if region is None:
            station, _ = StationChampsMission.objects.using(database).get_or_create(
                nomchampsmission_id=eglise.champsmission_id,
                nom_station='Station à définir',
                defaults={
                    'ResponsableStation': 'Aucun',
                    'ContactResponsableStation': 'Aucun',
                },
            )
            region = RegionChampsMission.objects.using(database).create(
                nom_station_id=station.pk,
                nom_region='Région à définir',
                ResponsableRegion='Aucun',
                ContactResponsableRegion='Aucun',
            )

        Eglise.objects.using(database).filter(pk=eglise.pk).update(NomRegion_id=region.pk)


def restaurer_rattachement_champ(apps, schema_editor):
    Eglise = apps.get_model('AppInvite', 'Eglise')
    RegionChampsMission = apps.get_model('AppInvite', 'RegionChampsMission')
    database = schema_editor.connection.alias

    for eglise in Eglise.objects.using(database).filter(
        NomRegion__isnull=False,
    ).only('pk', 'NomRegion_id').iterator():
        region = RegionChampsMission.objects.using(database).filter(
            pk=eglise.NomRegion_id,
        ).values_list('nom_station__nomchampsmission_id', flat=True).first()
        if region is not None:
            Eglise.objects.using(database).filter(pk=eglise.pk).update(champsmission_id=region)


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0023_mission_hierarchy_crud'),
    ]

    operations = [
        migrations.RunPython(rattacher_eglises_aux_regions, restaurer_rattachement_champ),
    ]
