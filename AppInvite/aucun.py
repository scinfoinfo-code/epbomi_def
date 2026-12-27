# -*- coding: utf-8 -*-
"""
Règle « Aucun » : un champ texte laissé vide (NULL ou chaîne vide) est
enregistré avec la valeur « Aucun » et jamais affiché « None ».

Les fonctions de ce module ne dépendent pas des modèles : elles servent à la
fois au signal pre_save (models.py) et à la migration qui corrige les anciens
enregistrements.
"""
from functools import lru_cache

from django.core import validators as dj_validators
from django.db import models

VALEUR_VIDE = 'Aucun'

# Champs d'audit remplis par le système : jamais touchés.
CHAMPS_EXCLUS = {
    'enregistre_par', 'cree_par', 'creerpar', 'auteur_crea',
    'modif_par', 'modifierpar', 'auteur_modif',
    'password', 'username',
}

_VALIDATEURS_NEUTRES = (dj_validators.MaxLengthValidator, dj_validators.ProhibitNullCharactersValidator)


def champ_concerne(champ):
    """True si `champ` (champ de modèle Django) doit recevoir « Aucun »
    quand il est vide : texte libre, non unique, sans liste de choix ni
    validateur de format (téléphone, e-mail, code...)."""
    if champ.primary_key or champ.unique or champ.name in CHAMPS_EXCLUS:
        return False
    if not (champ.blank or champ.null):
        return False  # champ obligatoire : jamais rempli à la place de l'utilisateur
    if not isinstance(champ, (models.CharField, models.TextField)):
        return False
    if isinstance(champ, (models.EmailField, models.URLField, models.SlugField)):
        return False
    if champ.choices and VALEUR_VIDE not in {str(c[0]) for c in champ.flatchoices}:
        return False
    if champ.max_length is not None and champ.max_length < len(VALEUR_VIDE):
        return False
    if any(not isinstance(v, _VALIDATEURS_NEUTRES) for v in champ.validators):
        return False
    return True


@lru_cache(maxsize=None)
def champs_concernes(modele):
    """Champs locaux (table propre du modèle) concernés par la règle.

    Mis en cache par modèle : la liste ne change pas pendant la vie du processus,
    alors qu'elle était recalculée (parcours de tous les champs et de leurs
    validateurs) à CHAQUE sauvegarde de n'importe quel objet via le signal pre_save.
    Retourne un tuple (immuable, donc sûr à partager)."""
    return tuple(c for c in modele._meta.local_fields if champ_concerne(c))
