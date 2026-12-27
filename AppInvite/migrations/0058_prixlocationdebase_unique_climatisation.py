from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0057_alter_programmeactivite_options_and_more'),
    ]

    operations = [
        migrations.AlterUniqueTogether(
            name='prixlocationdebase',
            unique_together={('eglise', 'NomSalle', 'NatureProgramme', 'Climatisation')},
        ),
    ]
