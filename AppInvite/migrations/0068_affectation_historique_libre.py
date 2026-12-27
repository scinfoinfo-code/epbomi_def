from django.db import migrations, models


class Migration(migrations.Migration):
    """Historique pastoral en saisie libre : nom et prénom tapés à la main sur AFFECTATION
    (sans ForeignKey vers PASTEUR)."""

    dependencies = [
        ('AppInvite', '0067_supprimer_quantite_reference'),
    ]

    operations = [
        migrations.AddField(
            model_name='affectation',
            name='nom_libre',
            field=models.CharField(blank=True, default='', max_length=100, verbose_name='Nom (saisie libre)'),
        ),
        migrations.AddField(
            model_name='affectation',
            name='prenom_libre',
            field=models.CharField(blank=True, default='', max_length=100, verbose_name='Prénom (saisie libre)'),
        ),
    ]
