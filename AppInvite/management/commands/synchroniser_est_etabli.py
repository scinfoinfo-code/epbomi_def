# -*- coding: utf-8 -*-
"""Recalcule « Est établi » de TOUS les pasteurs d'après leur rattachement à une église.

À lancer UNE fois après la mise à jour (les pasteurs déjà rattachés avant celle-ci
n'ont pas encore la case activée) :
    python manage.py synchroniser_est_etabli
Ensuite, la case se met à jour toute seule (affectation, création / modification d'une
église). Aucune autre donnée du pasteur n'est touchée.
"""
from django.core.management.base import BaseCommand

from AppInvite.models import Pasteur, synchroniser_est_etabli


class Command(BaseCommand):
    help = "Active « Est établi » pour les pasteurs rattachés à une église, le désactive sinon."

    def handle(self, *args, **options):
        ids = list(Pasteur.objects.values_list('pk', flat=True))
        modifies = synchroniser_est_etabli(ids)
        self.stdout.write(self.style.SUCCESS(
            f"{len(ids)} pasteur(s) examiné(s), {modifies} mis à jour."))
