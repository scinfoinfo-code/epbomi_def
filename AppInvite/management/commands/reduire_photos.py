# -*- coding: utf-8 -*-
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from AppInvite.images import SEUIL_OCTETS, max_px_pour, reduire_octets

EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.jfif'}


class Command(BaseCommand):
    help = ("Réduit les photos déjà présentes dans MEDIA_ROOT (800 px, CNI 1600 px). "
            "Le nom et le format des fichiers sont conservés : la base de données n'est pas touchée.")

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help="Affiche le gain sans modifier les fichiers.")

    def handle(self, *args, **options):
        racine = Path(settings.MEDIA_ROOT)
        avant = apres = modifies = 0
        for chemin in sorted(racine.rglob('*')):
            if not chemin.is_file() or chemin.suffix.lower() not in EXTENSIONS:
                continue
            if chemin.parent == racine:  # logos à la racine : laissés tels quels
                continue
            donnees = chemin.read_bytes()
            max_px = max_px_pour(str(chemin.relative_to(racine)))
            reduit = reduire_octets(donnees, max_px)
            if reduit is None:
                continue
            avant += len(donnees); apres += len(reduit); modifies += 1
            self.stdout.write(f"{chemin.relative_to(racine)} : {len(donnees)//1024} Ko -> {len(reduit)//1024} Ko")
            if not options['dry_run']:
                chemin.write_bytes(reduit)
        self.stdout.write(self.style.SUCCESS(
            f"{modifies} fichier(s) {'à réduire' if options['dry_run'] else 'réduit(s)'} : "
            f"{avant//1024} Ko -> {apres//1024} Ko"))
