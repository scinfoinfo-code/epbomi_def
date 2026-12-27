from datetime import date

from django.db import migrations, models


def _texte(depuis, ref):
    if not depuis:
        return "0 mois"
    total = (ref.year - depuis.year) * 12 + ref.month - depuis.month - (ref.day < depuis.day)
    total = max(total, 0)
    annees, mois = divmod(total, 12)
    parties = []
    if annees:
        parties.append(f"{annees} an{'s' if annees > 1 else ''}")
    if mois:
        parties.append(f"{mois} mois")
    return " ".join(parties) or "0 mois"


def recalculer_anciennete(apps, schema_editor):
    """Convertit les anciennes valeurs (entiers) en texte « 2 ans 9 mois »
    à partir de la date de prise de fonction."""
    Pasteur = apps.get_model('AppInvite', 'Pasteur')
    aujourd_hui = date.today()
    for p in Pasteur.objects.all().only('pk', 'date_prise_fonction'):
        Pasteur.objects.filter(pk=p.pk).update(
            anciennete=_texte(p.date_prise_fonction, aujourd_hui)
        )


class Migration(migrations.Migration):
    """Pasteur.anciennete : IntegerField -> CharField (« 2 ans 9 mois »),
    calculée automatiquement depuis la date de prise de fonction."""

    dependencies = [
        ('AppInvite', '0008_tresorerie_modif_par'),
    ]

    operations = [
        migrations.AlterField(
            model_name='pasteur',
            name='anciennete',
            field=models.CharField(blank=True, default='0 mois', max_length=30, null=True, verbose_name='Ancienneté'),
        ),
        migrations.RunPython(recalculer_anciennete, migrations.RunPython.noop),
    ]
