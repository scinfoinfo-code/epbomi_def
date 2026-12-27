from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0055_alter_reservationsalle_heurestotales'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='programmeactivite',
            name='NombreHeures',
        ),
    ]
