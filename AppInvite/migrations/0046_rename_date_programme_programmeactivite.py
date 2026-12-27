from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0045_remove_saintecene_nbresaintcene'),
    ]

    operations = [
        migrations.RenameField(
            model_name='programmeactivite',
            old_name='date_programme',
            new_name='date_programmeActivite',
        ),
        migrations.AlterField(
            model_name='programmeactivite',
            name='date_programmeActivite',
            field=models.DateField(verbose_name="Date du programme d'activité"),
        ),
        migrations.AlterModelOptions(
            name='programmeactivite',
            options={'ordering': ['-date_programmeActivite', '-id'],
                     'verbose_name': "Programme d'activité",
                     'verbose_name_plural': "Programmes d'activités"},
        ),
    ]
