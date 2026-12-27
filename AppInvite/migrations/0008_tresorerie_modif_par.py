from django.db import migrations, models


class Migration(migrations.Migration):
    """Trésorerie : ajout de « Modifié par » (rempli automatiquement avec le
    nom de l'utilisateur connecté, jamais saisi dans le formulaire)."""

    dependencies = [
        ('AppInvite', '0007_membre_champs_facultatifs'),
    ]

    operations = [
        migrations.AddField(
            model_name='tresorerie',
            name='modif_par',
            field=models.CharField(blank=True, default='', max_length=100, verbose_name='Modifié par'),
        ),
    ]
