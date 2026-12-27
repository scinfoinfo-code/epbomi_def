import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0029_naissance_date_presentation'),
    ]

    operations = [
        migrations.AlterField(
            model_name='eglisemaison',
            name='code_cellule',
            field=models.CharField(
                blank=True, null=True, max_length=8, verbose_name='Code cellule',
                help_text='Code alphanumérique de 8 caractères maximum (ex. CEL0001).',
                validators=[django.core.validators.RegexValidator(
                    regex='^[A-Za-z0-9]{1,8}$',
                    message="Le code cellule doit contenir de 1 à 8 caractères alphanumériques (lettres et/ou chiffres, sans espace ni caractère spécial). Exemple : CEL0001.",
                )],
            ),
        ),
    ]
