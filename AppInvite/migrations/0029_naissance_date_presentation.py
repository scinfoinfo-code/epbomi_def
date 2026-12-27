from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0028_deces_sans_cause_date_jour_bapteme'),
    ]

    operations = [
        migrations.AddField(
            model_name='naissance',
            name='date_presentation',
            field=models.DateField(blank=True, null=True, verbose_name="Date de présentation de l'enfant"),
        ),
    ]
