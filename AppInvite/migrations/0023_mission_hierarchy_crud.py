from django.db import migrations, models
import django.db.models.deletion
import AppInvite.models


def migrate_mission_hierarchy(apps, schema_editor):
    ChampsMission = apps.get_model('AppInvite', 'ChampsMission')
    TypeChampsMission = apps.get_model('AppInvite', 'TypeChampsMission')
    StationChampsMission = apps.get_model('AppInvite', 'StationChampsMission')
    RegionChampsMission = apps.get_model('AppInvite', 'RegionChampsMission')

    for champ in ChampsMission.objects.all().iterator():
        type_name = (champ.typedechamp_legacy or '').strip() or 'Aucun'
        type_champ, _ = TypeChampsMission.objects.get_or_create(
            lib_type_champ=type_name,
            defaults={
                'ResponsableTypeChamp': 'Aucun',
                'ContactResponsableTypeChamps': 'Aucun',
            },
        )
        champ.typedechamp_id = type_champ.pk
        champ.save(update_fields=['typedechamp'])

        station_name = (champ.stationduchamp_legacy or '').strip()
        region_name = (champ.regionduchamp_legacy or '').strip()
        if station_name.lower() in ('', 'aucun', 'none') and region_name.lower() not in ('', 'aucun', 'none'):
            station_name = 'Station non renseignée'
        if station_name.lower() not in ('', 'aucun', 'none'):
            station = StationChampsMission.objects.create(
                nomchampsmission_id=champ.pk,
                nom_station=station_name,
                ResponsableStation='Aucun',
                ContactResponsableStation='Aucun',
            )
            if region_name.lower() not in ('', 'aucun', 'none'):
                RegionChampsMission.objects.create(
                    nom_station_id=station.pk,
                    nom_region=region_name,
                    ResponsableRegion='Aucun',
                    ContactResponsableRegion='Aucun',
                )


def restore_mission_hierarchy(apps, schema_editor):
    ChampsMission = apps.get_model('AppInvite', 'ChampsMission')

    for champ in ChampsMission.objects.select_related('typedechamp').prefetch_related(
        'stationchampsmission_set__regionchampsmission_set'
    ).iterator(chunk_size=500):
        champ.typedechamp_legacy = champ.typedechamp.lib_type_champ
        station = champ.stationchampsmission_set.order_by('pk').first()
        champ.stationduchamp_legacy = station.nom_station if station else ''
        region = station.regionchampsmission_set.order_by('pk').first() if station else None
        champ.regionduchamp_legacy = region.nom_region if region else ''
        champ.save(update_fields=[
            'typedechamp_legacy',
            'stationduchamp_legacy',
            'regionduchamp_legacy',
        ])


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0022_corrige_noms_champs_et_table'),
    ]

    operations = [
        migrations.RenameField(
            model_name='champsmission',
            old_name='typedechamp',
            new_name='typedechamp_legacy',
        ),
        migrations.RenameField(
            model_name='champsmission',
            old_name='stationduchamp',
            new_name='stationduchamp_legacy',
        ),
        migrations.RenameField(
            model_name='champsmission',
            old_name='regionduchamp',
            new_name='regionduchamp_legacy',
        ),
        migrations.CreateModel(
            name='TypeChampsMission',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('lib_type_champ', models.CharField(max_length=50, verbose_name='Type de champ')),
                ('ResponsableTypeChamp', models.CharField(max_length=50, verbose_name='Responsable du champ')),
                ('ContactResponsableTypeChamps', models.CharField(max_length=20, validators=[AppInvite.models.validate_phone_max_digits], verbose_name='Contact du responsable')),
            ],
            options={
                'verbose_name': 'Type de champ de mission',
                'verbose_name_plural': 'Types de champs de mission',
                'db_table': 'TYPE_CHAMPS_MISSION',
            },
        ),
        migrations.AddField(
            model_name='champsmission',
            name='typedechamp',
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                to='AppInvite.typechampsmission',
                verbose_name='1- Type de champ',
            ),
        ),
        migrations.AddField(
            model_name='champsmission',
            name='ResponsableChamp',
            field=models.CharField(default='Aucun', max_length=50, verbose_name='Responsable du champ'),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='champsmission',
            name='ContactResponsableChamps',
            field=models.CharField(
                default='Aucun',
                max_length=20,
                validators=[AppInvite.models.validate_phone_max_digits],
                verbose_name='Contact du responsable',
            ),
            preserve_default=False,
        ),
        migrations.CreateModel(
            name='StationChampsMission',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nom_station', models.CharField(max_length=50, verbose_name='Nom de la station')),
                ('ResponsableStation', models.CharField(max_length=50, verbose_name='Responsable de la station')),
                ('ContactResponsableStation', models.CharField(max_length=20, validators=[AppInvite.models.validate_phone_max_digits], verbose_name='Contact du responsable')),
                ('nomchampsmission', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='AppInvite.champsmission', verbose_name='Champ de mission')),
            ],
            options={
                'verbose_name': 'Station de champ de mission',
                'verbose_name_plural': 'Stations de champs de mission',
                'db_table': 'STATION_CHAMPS_MISSION',
            },
        ),
        migrations.CreateModel(
            name='RegionChampsMission',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nom_region', models.CharField(max_length=50, verbose_name='Nom de la région')),
                ('ResponsableRegion', models.CharField(max_length=50, verbose_name='Responsable de la région')),
                ('ContactResponsableRegion', models.CharField(max_length=20, validators=[AppInvite.models.validate_phone_max_digits], verbose_name='Contact du responsable')),
                ('nom_station', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='AppInvite.stationchampsmission', verbose_name='Station de champ de mission')),
            ],
            options={
                'verbose_name': 'Région champ de mission',
                'verbose_name_plural': 'Régions champs de mission',
                'db_table': 'REGION_CHAMPS_MISSION',
            },
        ),
        migrations.CreateModel(
            name='ZoneChampsMission',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nom_zone', models.CharField(max_length=50, verbose_name='Nom de la zone')),
                ('ResponsableZone', models.CharField(max_length=50, verbose_name='Responsable de la zone')),
                ('ContactResponsableZone', models.CharField(max_length=20, validators=[AppInvite.models.validate_phone_max_digits], verbose_name='Contact du responsable')),
                ('nom_region', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='AppInvite.regionchampsmission', verbose_name='Région de champ de mission')),
            ],
            options={
                'verbose_name': 'Zone champ de mission',
                'verbose_name_plural': 'Zones champs de mission',
                'db_table': 'ZONE_CHAMPS_MISSION',
            },
        ),
        migrations.AddField(
            model_name='eglise',
            name='NomRegion',
            field=models.ForeignKey(
                blank=True,
                db_column='IDfREGIONCHAMPSMISSION',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='eglises_regionchampsmission',
                to='AppInvite.regionchampsmission',
                verbose_name='Région de champ de mission',
            ),
        ),
        migrations.AddField(
            model_name='eglise',
            name='NomZone',
            field=models.ForeignKey(
                blank=True,
                db_column='IDfZONECHAMPSMISSION',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='eglises_zonechampsmission',
                to='AppInvite.zonechampsmission',
                verbose_name='Zone de champ de mission',
            ),
        ),
        migrations.RunPython(migrate_mission_hierarchy, restore_mission_hierarchy),
        migrations.AlterField(
            model_name='champsmission',
            name='typedechamp',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                to='AppInvite.typechampsmission',
                verbose_name='1- Type de champ',
            ),
        ),
        migrations.RemoveField(
            model_name='champsmission',
            name='typedechamp_legacy',
        ),
        migrations.RemoveField(
            model_name='champsmission',
            name='stationduchamp_legacy',
        ),
        migrations.RemoveField(
            model_name='champsmission',
            name='regionduchamp_legacy',
        ),
        migrations.AlterField(
            model_name='champsmission',
            name='posteduchamp',
            field=models.CharField(
                db_default='Aucun',
                max_length=50,
                verbose_name='5- Poste',
            ),
        ),
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveField(
                    model_name='champsmission',
                    name='posteduchamp',
                ),
            ],
            database_operations=[],
        ),
    ]
