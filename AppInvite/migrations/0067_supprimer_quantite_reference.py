from django.db import migrations


class Migration(migrations.Migration):
    """L'inventaire n'utilise plus de « quantité de référence » : l'écart d'un inventaire APRÈS se calcule
    avec la quantité constatée de l'inventaire AVANT du même événement."""

    dependencies = [
        ('AppInvite', '0066_programme_accueil'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='ligneinventaire',
            name='quantite_reference',
        ),
    ]
