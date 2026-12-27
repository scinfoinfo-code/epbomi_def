"""ProgrammeActivite : TireResponsableProgrammeActivite devient TitreResponsableProgrammeActivite
(simple renommage de colonne, les données sont conservées)."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0064_programmeactivite_nouvelles_proprietes'),
    ]

    operations = [
        migrations.RenameField(
            model_name='programmeactivite',
            old_name='TireResponsableProgrammeActivite',
            new_name='TitreResponsableProgrammeActivite',
        ),
    ]
