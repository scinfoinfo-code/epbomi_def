# -*- coding: utf-8 -*-
"""Pour les cours de baptême DÉJÀ terminés (données antérieures à la règle) :
enregistre leurs inscrits « Terminé » comme baptisés et les inscrit au discipolat.

Usage :  python manage.py rattraper_baptises
"""
from types import SimpleNamespace

from django.core.management.base import BaseCommand

from AppInvite.models import SessionCoursBapteme
from AppInvite.views_bapteme import promouvoir_cours_termine


class Command(BaseCommand):
    help = "Baptise et inscrit au discipolat les inscrits terminés des cours de baptême déjà terminés."

    def handle(self, *args, **options):
        # Faux « request » : seul le nom de l'auteur est utilisé pour la traçabilité.
        request = SimpleNamespace(user=SimpleNamespace(
            is_authenticated=True, get_full_name=lambda: 'Système (rattrapage)',
            get_username=lambda: 'systeme', is_superuser=True), session={})
        total_b = total_d = 0
        for cours in SessionCoursBapteme.objects.filter(statut='TERMINE'):
            nb_b, nb_d = promouvoir_cours_termine(request, cours)
            total_b += nb_b
            total_d += nb_d
        self.stdout.write(self.style.SUCCESS(
            f"{total_b} baptisé(s) créé(s), {total_d} inscription(s) au discipolat."))
