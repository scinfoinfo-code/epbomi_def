import django.core.validators
from decimal import Decimal
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0050_sous_menu_tableau_de_bord'),
    ]

    operations = [
        migrations.AddField(
            model_name='programmeactivite',
            name='NombreHeures',
            field=models.DecimalField(
                blank=True, decimal_places=2, help_text='Saisie manuelle (ex. 2 ou 1,5).',
                max_digits=5, null=True,
                validators=[django.core.validators.MinValueValidator(0)],
                verbose_name="Nombre d'heures",
            ),
        ),
    ]
