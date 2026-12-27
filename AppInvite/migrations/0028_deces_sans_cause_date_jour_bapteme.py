from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0027_rename_eglise_type_to_type_eglise'),
    ]

    operations = [
        # Décès : la propriété « cause » est retirée.
        migrations.RemoveField(
            model_name='deces',
            name='cause',
        ),
        # Baptisé : date du jour de baptême (reprise à l'identique dans la fiche membre).
        migrations.AlterField(
            model_name='baptise',
            name='date_bapteme',
            field=models.DateField(
                blank=True, null=True, default=django.utils.timezone.localdate,
                help_text="Jour où le nouveau a été baptisé : cette date est reprise à l'identique dans sa fiche membre.",
                verbose_name='Date du jour de baptême',
            ),
        ),
    ]
