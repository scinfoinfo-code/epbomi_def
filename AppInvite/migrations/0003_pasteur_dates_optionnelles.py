from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0002_alter_membre_num_porte_alter_membre_quartier'),
    ]

    operations = [
        migrations.AlterField(
            model_name='pasteur',
            name='date_nais',
            field=models.DateField(blank=True, null=True, verbose_name='Date de naissance'),
        ),
        migrations.AlterField(
            model_name='pasteur',
            name='date_bapt',
            field=models.DateField(blank=True, null=True, verbose_name='Date de baptême'),
        ),
        migrations.AlterField(
            model_name='pasteur',
            name='date_prise_fonction',
            field=models.DateField(blank=True, null=True, verbose_name='Date de prise de fonction'),
        ),
        migrations.AlterField(
            model_name='pasteur',
            name='date_mariage',
            field=models.DateField(blank=True, null=True, verbose_name='Date de mariage'),
        ),
    ]
