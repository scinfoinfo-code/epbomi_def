from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0026_eglise_region_zone_hierarchie'),
    ]

    operations = [
        migrations.RenameField(
            model_name='eglise',
            old_name='type',
            new_name='typeEglise',
        ),
    ]
