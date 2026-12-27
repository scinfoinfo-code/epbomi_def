import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0030_eglisemaison_code_cellule_8'),
    ]

    operations = [
        migrations.AddField(
            model_name='ministereauseineglise',
            name='pasteur_tete',
            field=models.ForeignKey(
                blank=True, null=True, db_column='IDfPASTEUR_TETE',
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='ministeres_diriges', to='AppInvite.pasteur',
                verbose_name='Pasteur à la tête du ministère',
            ),
        ),
    ]
