from django.db import migrations, models

from AppInvite.models import Invite


class Migration(migrations.Migration):
    """Classe Membre : seuls `nom` et `prenoms` restent obligatoires.

    Aucun changement de structure en base (les colonnes restent NOT NULL,
    une valeur vide est enregistrée comme chaîne vide / 0) : on autorise
    seulement le formulaire à les laisser vides (blank=True).
    """

    dependencies = [
        ('AppInvite', '0006_alter_pasteur_mle_pst'),
    ]

    operations = [
        migrations.AlterField(
            model_name='membre',
            name='age',
            field=models.IntegerField(blank=True, default=0),
        ),
        migrations.AlterField(
            model_name='membre',
            name='communaute_origine',
            field=models.CharField(blank=True, default='N/C', max_length=50, verbose_name="Communauté d'origine"),
        ),
        migrations.AlterField(
            model_name='membre',
            name='responsabilite',
            field=models.CharField(blank=True, default='Ouvrier', max_length=50, verbose_name='Responsabilité'),
        ),
        migrations.AlterField(
            model_name='membre',
            name='situation_matrimoniale',
            field=models.CharField(
                blank=True, max_length=50, verbose_name='Situation matrimoniale',
                choices=[('enfant', 'enfant'), ('Célibataire', 'Célibataire'), ('Marié', 'Marié'),
                         ('Divorcé', 'Divorcé'), ('Veuf', 'Veuf')],
            ),
        ),
        migrations.AlterField(
            model_name='membre',
            name='commune',
            field=models.CharField(blank=True, choices=Invite.COMMUNES, max_length=50, verbose_name='Commune de residence'),
        ),
    ]
