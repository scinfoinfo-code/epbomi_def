# -*- coding: utf-8 -*-
"""Aligne la date de baptême de TOUTES les fiches membres issues d'un baptisé
sur la date du jour de baptême enregistrée dans Baptise.

Usage :  python manage.py synchroniser_dates_bapteme
"""
from django.core.management.base import BaseCommand

from AppInvite.models import Baptise, synchroniser_date_bapteme


class Command(BaseCommand):
    help = "Recopie Baptise.date_bapteme dans Membre.date_bapt pour les membres déjà existants."

    def handle(self, *args, **options):
        total = 0
        for baptise in Baptise.objects.exclude(date_bapteme__isnull=True).iterator():
            total += synchroniser_date_bapteme(baptise)
        self.stdout.write(self.style.SUCCESS(f"{total} fiche(s) membre alignée(s)."))
