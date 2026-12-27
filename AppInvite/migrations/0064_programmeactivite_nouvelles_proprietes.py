"""ProgrammeActivite : remplace les anciennes propriétés par les nouvelles.

SUPPRIMÉES : NomCompletOrateur, FonctionOrateur, ThemeTraite, RefBiblique, ResumeMessage
             (ces informations vivent désormais dans le modèle Culte, table CULTES).
AJOUTÉES   : nature_programmeActivite (liste de choix), NCResponsableProgrammeActivite,
             TireResponsableProgrammeActivite, ContactResponsableProgrammeActivite,
             ModerateurProgrammeActivite.

Les activités déjà enregistrées reçoivent la nature « Autre » (modifiable ensuite) ; les
valeurs des anciennes colonnes sont perdues : sauvegardez la table ACTIVITES avant de migrer
si vous voulez les conserver.
"""
from django.db import migrations, models

CHOIX_NATURE = [
    ('Culte', 'Culte'), ('Réunion', 'Réunion'), ('Activité spéciale', 'Activité spéciale'),
    ('Conférence', 'Conférence'), ('Séminaire', 'Séminaire'), ('Formation', 'Formation'),
    ('Concert', 'Concert'), ('Veille', 'Veillée'), ('Théatre', 'Théâtre'), ('Autre', 'Autre'),
]


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0063_culte'),
    ]

    operations = [
        migrations.AddField(
            model_name='programmeactivite',
            name='nature_programmeActivite',
            field=models.CharField(choices=CHOIX_NATURE, default='Autre', max_length=200,
                                   verbose_name="Nature du programme d'activité"),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='programmeactivite',
            name='NCResponsableProgrammeActivite',
            field=models.CharField(blank=True, max_length=150, null=True, verbose_name="Responsable de l'activité"),
        ),
        migrations.AddField(
            model_name='programmeactivite',
            name='TireResponsableProgrammeActivite',
            field=models.CharField(blank=True, max_length=100, null=True, verbose_name='Titre du responsable'),
        ),
        migrations.AddField(
            model_name='programmeactivite',
            name='ContactResponsableProgrammeActivite',
            field=models.CharField(blank=True, max_length=100, null=True, verbose_name='Contact du responsable'),
        ),
        migrations.AddField(
            model_name='programmeactivite',
            name='ModerateurProgrammeActivite',
            field=models.CharField(blank=True, max_length=150, null=True, verbose_name="Modérateur de l'activité"),
        ),
        migrations.RemoveField(model_name='programmeactivite', name='NomCompletOrateur'),
        migrations.RemoveField(model_name='programmeactivite', name='FonctionOrateur'),
        migrations.RemoveField(model_name='programmeactivite', name='ThemeTraite'),
        migrations.RemoveField(model_name='programmeactivite', name='RefBiblique'),
        migrations.RemoveField(model_name='programmeactivite', name='ResumeMessage'),
    ]
