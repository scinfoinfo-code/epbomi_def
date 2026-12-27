# -*- coding: utf-8 -*-
"""Outils de sécurité transverses.

- Limitation des tentatives de connexion (anti brute-force).
- Redirection « retour » sûre (pas de redirection ouverte).
- Validation de taille / extension des fichiers envoyés.
- Service protégé des fichiers du dossier media/.
"""
import mimetypes
import os
import re

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.core.cache import cache
from django.core.exceptions import SuspiciousFileOperation, ValidationError
from django.db import models
from django.http import FileResponse, Http404, HttpResponse
from django.utils._os import safe_join
from django.utils.http import url_has_allowed_host_and_scheme
from urllib.parse import quote

# --------------------------------------------------------------------------
# Anti brute-force
# --------------------------------------------------------------------------
MAX_ECHECS_COMPTE = 5      # échecs tolérés par (identifiant + adresse IP)
MAX_ECHECS_IP = 30         # échecs tolérés par adresse IP (tous identifiants)
DUREE_BLOCAGE = 15 * 60    # fenêtre / durée de blocage, en secondes

MESSAGE_BLOCAGE = (
    "Trop de tentatives de connexion échouées. "
    "Veuillez réessayer dans quelques minutes."
)


def _ip(request):
    # REMOTE_ADDR uniquement : X-Forwarded-For est falsifiable par le client.
    return request.META.get('REMOTE_ADDR', '') or 'inconnue'


def _cles(request, username):
    ip = _ip(request)
    nom = (username or '').strip().lower()[:150]
    return f'loginfail:u:{ip}:{nom}', f'loginfail:ip:{ip}'


def _incrementer(cle):
    if cache.add(cle, 1, DUREE_BLOCAGE):
        return 1
    try:
        return cache.incr(cle)
    except ValueError:
        cache.set(cle, 1, DUREE_BLOCAGE)
        return 1


def connexion_bloquee(request, username):
    cle_compte, cle_ip = _cles(request, username)
    return (
        (cache.get(cle_compte) or 0) >= MAX_ECHECS_COMPTE
        or (cache.get(cle_ip) or 0) >= MAX_ECHECS_IP
    )


def enregistrer_echec(request, username):
    cle_compte, cle_ip = _cles(request, username)
    _incrementer(cle_compte)
    _incrementer(cle_ip)


def effacer_echecs(request, username):
    cle_compte, _ = _cles(request, username)
    cache.delete(cle_compte)


# --------------------------------------------------------------------------
# Redirection « retour » sûre
# --------------------------------------------------------------------------
def cible_referer_sure(request, defaut):
    """Renvoie le Referer seulement s'il pointe vers ce site, sinon `defaut`."""
    ref = request.META.get('HTTP_REFERER', '')
    if ref and url_has_allowed_host_and_scheme(
        ref, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return ref
    return defaut


# --------------------------------------------------------------------------
# Validation des fichiers envoyés
# --------------------------------------------------------------------------
EXTENSIONS_IMAGES = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}
EXTENSIONS_PIECES = EXTENSIONS_IMAGES | {'.pdf'}


def _extension(nom):
    return os.path.splitext(nom or '')[1].lower()


def _nouveau_fichier(fichier):
    """Vrai si le fichier vient d'être envoyé (pas un fichier déjà en base)."""
    return fichier is not None and not getattr(fichier, '_committed', True)


def valider_taille_fichier(fichier):
    if not _nouveau_fichier(fichier):
        return
    limite = getattr(settings, 'UPLOAD_MAX_BYTES', 5 * 1024 * 1024)
    if fichier.size > limite:
        raise ValidationError(
            "Le fichier est trop volumineux (maximum %(max)s Mo).",
            code='fichier_trop_gros', params={'max': limite // (1024 * 1024)},
        )


def valider_extension_image(fichier):
    if _nouveau_fichier(fichier) and _extension(fichier.name) not in EXTENSIONS_IMAGES:
        raise ValidationError(
            "Format d'image non autorisé (JPG, PNG, WEBP ou GIF).", code='extension',
        )


def valider_extension_piece(fichier):
    if _nouveau_fichier(fichier) and _extension(fichier.name) not in EXTENSIONS_PIECES:
        raise ValidationError(
            "Format non autorisé (PDF, JPG, PNG, WEBP ou GIF).", code='extension',
        )


def brancher_validateurs(app_config):
    """Ajoute, à l'exécution, les validateurs à tous les champs fichier/image.

    Aucune migration n'est nécessaire : seuls les validateurs explicites
    (`_validators`) apparaissent dans les migrations, pas cette liste cachée.
    """
    for modele in app_config.get_models():
        for champ in modele._meta.concrete_fields:
            if isinstance(champ, models.ImageField):
                voulus = [valider_taille_fichier, valider_extension_image]
            elif isinstance(champ, models.FileField):
                voulus = [valider_taille_fichier, valider_extension_piece]
            else:
                continue
            for v in voulus:
                if v not in champ.validators:
                    champ.validators.append(v)


# --------------------------------------------------------------------------
# Fichiers temporaires (voir utils.py)
# --------------------------------------------------------------------------
MOTIF_TEMP = re.compile(r'^tmp_uploads/[0-9a-f]{32}\.[a-z0-9]{1,5}$')


def chemin_temp_valide(chemin):
    return bool(chemin) and bool(MOTIF_TEMP.match(chemin))


# --------------------------------------------------------------------------
# Service protégé du dossier media/
# --------------------------------------------------------------------------
EXTENSIONS_AFFICHABLES = EXTENSIONS_PIECES


def media_protege(request, path):
    """Sert les fichiers de media/.

    - Les fichiers à la racine (logo) restent publics : ils servent à la page de connexion.
    - Tout sous-dossier (photos, CNI, pièces comptables…) exige une session ouverte.
    En production, préférer nginx (`internal` + X-Accel-Redirect) pour la performance.
    """
    chemin_relatif = path.replace('\\', '/').strip('/')
    public = '/' not in chemin_relatif
    # Authentification AVANT toute vérification d'existence : un anonyme ne doit pas
    # pouvoir deviner quels fichiers existent (404 vs redirection).
    if not public and not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
    try:
        chemin = safe_join(settings.MEDIA_ROOT, chemin_relatif)
    except (SuspiciousFileOperation, ValueError):
        raise Http404
    if not os.path.isfile(chemin):
        raise Http404

    type_mime = mimetypes.guess_type(chemin)[0] or 'application/octet-stream'
    # Tout ce qui n'est pas image/PDF est téléchargé, jamais exécuté par le navigateur.
    en_ligne = _extension(chemin) in EXTENSIONS_AFFICHABLES
    prefixe_accel = getattr(settings, 'MEDIA_X_ACCEL_PREFIX', '')
    if prefixe_accel:
        # Production : l'accès est contrôlé ici, puis nginx envoie le fichier (location « internal »).
        reponse = HttpResponse(content_type=type_mime)
        reponse['X-Accel-Redirect'] = prefixe_accel.rstrip('/') + '/' + quote(chemin_relatif)
        nom = os.path.basename(chemin).replace('"', '')
        reponse['Content-Disposition'] = f'{"inline" if en_ligne else "attachment"}; filename="{nom}"'
    else:
        reponse = FileResponse(open(chemin, 'rb'), content_type=type_mime, as_attachment=not en_ligne)
    if not public:
        reponse['Cache-Control'] = 'private, max-age=3600'
    return reponse
