# -*- coding: utf-8 -*-
"""Réduction automatique des images envoyées (photos d'invités, de pasteurs, de membres, CNI).

Une photo de téléphone fait souvent 2 à 5 Mo. Elle est réduite à l'envoi
(800 px pour une photo, 1600 px pour une CNI afin de rester lisible), sans
changer son format ni son nom : la page qui l'affiche télécharge alors
quelques dizaines de Ko au lieu de plusieurs Mo.
"""
import io
import logging
import os

from django.core.files.base import ContentFile
from django.db import models
from django.db.models.signals import pre_save

logger = logging.getLogger(__name__)

MAX_PHOTO_PX = 800
MAX_DOCUMENT_PX = 1600
QUALITE_JPEG = 82
SEUIL_OCTETS = 150 * 1024  # en dessous, et si les dimensions sont déjà bonnes, on ne touche à rien


def max_px_pour(nom_champ):
    return MAX_DOCUMENT_PX if 'cni' in nom_champ.lower() else MAX_PHOTO_PX


def reduire_octets(donnees, max_px):
    """Retourne les octets de l'image réduite, ou None s'il n'y a rien à gagner
    (déjà petite, format inconnu, fichier illisible)."""
    from PIL import Image, ImageOps

    try:
        img = Image.open(io.BytesIO(donnees))
        fmt = (img.format or '').upper()
        if fmt not in ('JPEG', 'PNG', 'WEBP'):
            return None
        if len(donnees) <= SEUIL_OCTETS and max(img.size) <= max_px:
            return None
        img = ImageOps.exif_transpose(img)  # respecte l'orientation des photos de téléphone
        img.thumbnail((max_px, max_px), Image.LANCZOS)
        sortie = io.BytesIO()
        if fmt == 'JPEG':
            img.convert('RGB').save(sortie, 'JPEG', quality=QUALITE_JPEG, optimize=True, progressive=True)
        elif fmt == 'PNG':
            img.save(sortie, 'PNG', optimize=True)
        else:
            img.save(sortie, 'WEBP', quality=QUALITE_JPEG)
        resultat = sortie.getvalue()
        return resultat if len(resultat) < len(donnees) else None
    except Exception:  # une image illisible ne doit jamais bloquer l'enregistrement
        logger.warning("Réduction d'image ignorée (fichier illisible).", exc_info=True)
        return None


def reduire_images_avant_enregistrement(sender, instance, raw=False, **kwargs):
    """pre_save : réduit chaque image nouvellement envoyée sur l'objet."""
    if raw:
        return
    for champ in sender._meta.concrete_fields:
        if not isinstance(champ, models.ImageField):
            continue
        fichier = getattr(instance, champ.name, None)
        if not fichier or getattr(fichier, '_committed', True):
            continue  # pas de nouvel envoi
        try:
            fichier.file.seek(0)
            donnees = fichier.file.read()
            fichier.file.seek(0)
        except Exception:
            continue
        reduit = reduire_octets(donnees, max_px_pour(champ.name))
        if reduit is not None:
            fichier.save(os.path.basename(fichier.name), ContentFile(reduit), save=False)


def brancher_signaux(app_config):
    for modele in app_config.get_models():
        if any(isinstance(f, models.ImageField) for f in modele._meta.concrete_fields):
            pre_save.connect(
                reduire_images_avant_enregistrement, sender=modele,
                dispatch_uid=f'reduire_images_{modele.__name__}',
            )
