from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0024_eglise_region_parent'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='eglise',
            name='champsmission',
        ),
    ]
