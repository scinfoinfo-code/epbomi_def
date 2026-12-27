"""Étape 2/3 : reprend les réservations existantes dans PrixlocationdeBase.

Pour chaque église, chaque couple (salle, nature de programme) déjà utilisé par une réservation
devient une ligne de PrixlocationdeBase (les noms sont comparés sans tenir compte de la casse ni
des espaces en trop). Le prix à l'heure de la ligne est celui de la première réservation qui a
un montant : montant / heures. Chaque réservation garde son propre prix à l'heure et ses heures
totales (son montant ne change donc pas) et pointe vers la ligne correspondante.
Les prix repris sont à VÉRIFIER dans « Prix de location » (menu Finance).
"""
from decimal import Decimal, ROUND_HALF_UP

from django.db import migrations

DEUX = Decimal('0.01')


def _norm(texte):
    return ' '.join((texte or '').split())


def reprendre(apps, schema_editor):
    Reservation = apps.get_model('AppInvite', 'ReservationSalle')
    Base = apps.get_model('AppInvite', 'PrixlocationdeBase')
    bases = {}
    for r in Reservation.objects.order_by('pk').iterator():
        salle = _norm(r.NomSalleTexte) or 'Salle'
        nature = _norm(r.NatureProgramme) or 'Non précisée'
        heures = Decimal('0.00')
        if r.datedebut_programme and r.datefin_programme and r.datefin_programme > r.datedebut_programme:
            heures = (Decimal(str((r.datefin_programme - r.datedebut_programme).total_seconds()))
                      / Decimal(3600)).quantize(DEUX, rounding=ROUND_HALF_UP)
        prix_heure = Decimal('0.00')
        if heures > 0 and r.PrixLocation:
            prix_heure = (Decimal(r.PrixLocation) / heures).quantize(DEUX, rounding=ROUND_HALF_UP)
        cle = (r.eglise_id, salle.lower(), nature.lower())
        base = bases.get(cle)
        if base is None:
            base = Base.objects.filter(
                eglise_id=r.eglise_id, NomSalle__iexact=salle, NatureProgramme__iexact=nature).first()
            if base is None:
                base = Base.objects.create(
                    eglise_id=r.eglise_id, NomSalle=salle, NatureProgramme=nature,
                    PrixLocation_heure=prix_heure, enregistre_par='Reprise des données')
            bases[cle] = base
        elif not base.PrixLocation_heure and prix_heure:
            base.PrixLocation_heure = prix_heure
            base.save(update_fields=['PrixLocation_heure'])
        Reservation.objects.filter(pk=r.pk).update(
            NomSalle=base, PrixHeure=prix_heure, HeuresTotales=heures)


def restaurer(apps, schema_editor):
    Reservation = apps.get_model('AppInvite', 'ReservationSalle')
    for r in Reservation.objects.select_related('NomSalle').iterator():
        if r.NomSalle_id:
            Reservation.objects.filter(pk=r.pk).update(NomSalleTexte=r.NomSalle.NomSalle)


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0038_prixlocationdebase'),
    ]

    operations = [
        migrations.RunPython(reprendre, restaurer),
    ]
