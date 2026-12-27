"""Sauvegarde la base PostgreSQL dans un fichier .dump (format pg_dump « custom »).

À lancer AVANT chaque `migrate` en production :
    python manage.py sauvegarder_base
Le fichier est créé dans le dossier `sauvegardes/` (ignoré par git).

Restauration :
    pg_restore --clean --if-exists -d NOM_BASE -U UTILISATEUR -h HOTE sauvegardes/FICHIER.dump

Sous Windows, si `pg_dump` n'est pas dans le PATH :
    python manage.py sauvegarder_base --pg-dump "C:\\Program Files\\PostgreSQL\\16\\bin\\pg_dump.exe"
"""
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Sauvegarde la base PostgreSQL (pg_dump) dans le dossier sauvegardes/."

    def add_arguments(self, parser):
        parser.add_argument('--pg-dump', default='pg_dump', help="Chemin de pg_dump si absent du PATH.")
        parser.add_argument('--dossier', default=None, help="Dossier de destination (défaut : sauvegardes/).")

    def handle(self, *args, **options):
        base = settings.DATABASES['default']
        if 'postgresql' not in base['ENGINE']:
            raise CommandError("Cette commande ne gère que PostgreSQL.")
        exe = shutil.which(options['pg_dump']) or (options['pg_dump'] if os.path.isfile(options['pg_dump']) else None)
        if not exe:
            raise CommandError("pg_dump introuvable : ajoutez-le au PATH ou utilisez --pg-dump \"chemin\\pg_dump.exe\".")

        dossier = Path(options['dossier'] or settings.BASE_DIR / 'sauvegardes')
        dossier.mkdir(parents=True, exist_ok=True)
        fichier = dossier / f"{base['NAME']}_{datetime.now():%Y-%m-%d_%H%M%S}.dump"

        # Le mot de passe passe par l'environnement (jamais dans la ligne de commande).
        env = dict(os.environ, PGPASSWORD=str(base.get('PASSWORD') or ''))
        commande = [
            exe, '-Fc', '-h', str(base.get('HOST') or 'localhost'), '-p', str(base.get('PORT') or 5432),
            '-U', str(base['USER']), '-f', str(fichier), str(base['NAME']),
        ]
        resultat = subprocess.run(commande, env=env, capture_output=True, text=True)
        if resultat.returncode != 0:
            fichier.unlink(missing_ok=True)
            raise CommandError(f"Échec de pg_dump : {resultat.stderr.strip()}")
        taille = fichier.stat().st_size / 1024 / 1024
        self.stdout.write(self.style.SUCCESS(f"Sauvegarde créée : {fichier} ({taille:.1f} Mo)"))
