# -*- coding: utf-8 -*-
"""Verse en trésorerie les réservations de salle « Validée » qui n'y figurent pas encore.

Utile une seule fois, si des demandes ont été validées AVANT la mise en service du
module (ou depuis l'administration Django avec un ancien code). Idempotent : une
demande déjà liée à une ligne de trésorerie n'est jamais versée deux fois.

    python manage.py synchroniser_reservations_tresorerie            # exécute
    python manage.py synchroniser_reservations_tresorerie --simulation   # affiche seulement
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from AppInvite.models import ReservationSalle


class Command(BaseCommand):
    help = "Verse en trésorerie les réservations validées qui n'ont pas encore de mouvement."

    def add_arguments(self, parser):
        parser.add_argument('--simulation', action='store_true', help="n'écrit rien, liste seulement")

    def handle(self, *args, **options):
        a_verser = ReservationSalle.objects.filter(
            StatusDemande=ReservationSalle.STATUT_VALIDEE, mouvement__isnull=True, TotalPaye__gt=0,
        ).select_related('eglise', 'NomSalle').order_by('pk')
        n = 0
        for r in a_verser:
            self.stdout.write(f"#{r.pk} {r.eglise} : {r.nom_salle} — {r.TotalPaye} FCFA")
            if options['simulation']:
                continue
            with transaction.atomic():
                if not r.date_validation:
                    r.date_validation = r.modifie_le.date()
                    ReservationSalle.objects.filter(pk=r.pk).update(date_validation=r.date_validation)
                r._deverser_en_tresorerie()
            n += 1
        self.stdout.write(self.style.SUCCESS(
            f"{a_verser.count()} demande(s) concernée(s)" + ("" if options['simulation'] else f", {n} versée(s).")))
