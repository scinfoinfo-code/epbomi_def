"""Trésorerie : « Type » devient « TypeEntree » et un champ « TypeSortie » est ajouté.

- TypeTransaction est renommé TypeEntree (même table, mêmes données).
- Tresorerie.type_mouvement devient Tresorerie.type_entree (facultatif).
- Nouveau modèle TypeSortie + champ Tresorerie.type_sortie (facultatif).
- Reprise des données : les mouvements qui étaient des DÉPENSES gardent leur
  ancien libellé, mais comme TypeSortie (le type d'entrée est alors vidé).
"""
import django.db.models.deletion
from django.db import migrations, models


def depenses_vers_type_sortie(apps, schema_editor):
    Tresorerie = apps.get_model('AppInvite', 'Tresorerie')
    TypeSortie = apps.get_model('AppInvite', 'TypeSortie')
    TypeEntree = apps.get_model('AppInvite', 'TypeEntree')
    anciens_types = set()
    for mouvement in Tresorerie.objects.filter(depense__gt=0, type_entree__isnull=False).select_related('type_entree'):
        type_sortie, _ = TypeSortie.objects.get_or_create(libelle=mouvement.type_entree.libelle)
        anciens_types.add(mouvement.type_entree_id)
        Tresorerie.objects.filter(pk=mouvement.pk).update(type_sortie=type_sortie, type_entree=None)
    # Un ancien type qui ne servait qu'à des dépenses n'a plus sa place dans les types d'entrée.
    for pk in anciens_types:
        if not Tresorerie.objects.filter(type_entree_id=pk).exists():
            TypeEntree.objects.filter(pk=pk).delete()


def type_sortie_vers_entree(apps, schema_editor):
    """Retour arrière : le type de sortie redevient le « Type » unique."""
    Tresorerie = apps.get_model('AppInvite', 'Tresorerie')
    TypeEntree = apps.get_model('AppInvite', 'TypeEntree')
    for mouvement in Tresorerie.objects.filter(type_entree__isnull=True).select_related('type_sortie'):
        libelle = mouvement.type_sortie.libelle if mouvement.type_sortie_id else 'Non précisé'
        type_entree, _ = TypeEntree.objects.get_or_create(libelle=libelle)
        Tresorerie.objects.filter(pk=mouvement.pk).update(type_entree=type_entree)


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0012_alter_sessioncoursbapteme_eglise_and_more'),
    ]

    operations = [
        migrations.RenameModel(old_name='TypeTransaction', new_name='TypeEntree'),
        migrations.AlterModelOptions(
            name='typeentree',
            options={'ordering': ['libelle'], 'verbose_name': "Type d'entrée", 'verbose_name_plural': "Types d'entrée"},
        ),
        migrations.AlterField(
            model_name='typeentree',
            name='libelle',
            field=models.CharField(max_length=100, unique=True, verbose_name="Libellé du type d'entrée"),
        ),
        migrations.CreateModel(
            name='TypeSortie',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('libelle', models.CharField(max_length=100, unique=True, verbose_name='Libellé du type de sortie')),
                ('actif', models.BooleanField(default=True)),
            ],
            options={
                'verbose_name': 'Type de sortie',
                'verbose_name_plural': 'Types de sortie',
                'db_table': 'TRESORERIE_TYPES_SORTIE',
                'ordering': ['libelle'],
            },
        ),
        migrations.RenameField(model_name='tresorerie', old_name='type_mouvement', new_name='type_entree'),
        migrations.AlterField(
            model_name='tresorerie',
            name='type_entree',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name='mouvements', to='AppInvite.typeentree',
                                    verbose_name="Type d'entrée"),
        ),
        migrations.AddField(
            model_name='tresorerie',
            name='type_sortie',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name='mouvements', to='AppInvite.typesortie',
                                    verbose_name='Type de sortie'),
        ),
        migrations.RunPython(depenses_vers_type_sortie, type_sortie_vers_entree),
    ]
