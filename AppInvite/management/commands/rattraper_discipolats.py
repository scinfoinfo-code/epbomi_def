# -*- coding: utf-8 -*-
"""Inscrit au discipolat tous les baptisés qui n'y sont pas encore (données anciennes).

Usage :  python manage.py rattraper_discipolats
"""
from types import SimpleNamespace

from django.core.management.base import BaseCommand

from AppInvite.models import Baptise, Discipolat, SessionBapteme
from AppInvite.views_bapteme import _assurer_discipolat


class Command(BaseCommand):
    help = "Inscrit automatiquement au discipolat les baptisés qui n'y sont pas encore."

    def handle(self, *args, **options):
        # Faux « request » : seul le nom de l'auteur est utilisé pour la traçabilité.
        request = SimpleNamespace(user=SimpleNamespace(
            is_authenticated=True, get_full_name=lambda: 'Système (rattrapage)',
            get_username=lambda: 'systeme', is_superuser=True), session={})
        total = 0
        for session in SessionBapteme.objects.all():
            _, nb = _assurer_discipolat(request, session)
            total += nb
        sans = Baptise.objects.filter(session_bapteme__isnull=True).exclude(
            pk__in=Discipolat.objects.values('baptise_id')).count()
        self.stdout.write(self.style.SUCCESS(f"{total} baptisé(s) inscrit(s) au discipolat."))
        if sans:
            self.stdout.write(self.style.WARNING(f"{sans} baptisé(s) sans baptême père : à rattacher manuellement."))
