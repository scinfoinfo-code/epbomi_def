from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0051_programmeactivite_nombreheures'),
    ]

    operations = [
        migrations.AddField(
            model_name='reservationsalle',
            name='HeuresSaisiesManuellement',
            field=models.BooleanField(default=False, editable=False,
                                      verbose_name='Heures saisies manuellement'),
        ),
    ]
