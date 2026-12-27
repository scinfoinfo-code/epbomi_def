# -*- coding: utf-8 -*-
"""Outils partagés par les tests : menus d'une installation réelle + jeu de droits de TEST.

La base de test démarre vide (aucun menu) ; les profils restreints n'ont alors aucun droit.
`installer_menus_et_droits()` recrée le catalogue de sous-menus de l'application (voir
sql.txt et la migration 0035) puis coche, comme le ferait un administrateur dans « Droits par
profil », un jeu de droits de TEST. Ce jeu n'existe que dans les tests : l'application,
elle, ne contient aucun droit par profil écrit en dur.
"""
from .models import AutorisationRole, Menus, SousMenu

_L = {'peut_lire': True}
_LC = {'peut_lire': True, 'peut_creer': True}
_LE = {'peut_lire': True, 'peut_creer': True, 'peut_modifier': True}
_TOUS = {'peut_lire': True, 'peut_creer': True, 'peut_modifier': True, 'peut_supprimer': True}


def _commence_par(url, prefixes):
    return any(url == p.rstrip('/') or url.startswith(p) for p in prefixes)


def droits_de_test(role, url):
    """Cases cochées (jeu de test) pour `role` sur le sous-menu `url`, ou None."""
    if role == 'UTILISATEUR_EGLISE':
        return None if _commence_par(url, ('/finance/', '/rapports/finances/', '/operateurs/')) else _L
    if role == 'UTILISATEUR_MINISTERE':
        return _LE if _commence_par(url, ('/membres/',)) else None
    if role == 'UTILISATEUR_FINANCIER':
        if url in ('/finance/', '/finance/engagements/', '/finance/reservations/'):
            return _LC
        if url in ('/finance/reservations/recapitulatif/', '/finance/prix-location/'):
            return _L
        return None
    if role == 'ADMIN_FINANCIER':
        if url in (
            '/finance/', '/finance/globale/', '/finance/engagements/',
            '/finance/reservations/', '/finance/reservations/recapitulatif/',
            '/finance/prix-location/',
        ) or _commence_par(url, ('/rapports/finances/',)):
            return _L
        return None
    if role in ('FORMATEUR NC', 'GESTIONNAIRE PATRIMOINE'):
        return None if _commence_par(url, ('/finance/', '/rapports/finances/')) else _TOUS
    return None


def cocher_droits_de_test():
    for sm in SousMenu.objects.filter(actif=True):
        for role in ('UTILISATEUR_EGLISE', 'UTILISATEUR_MINISTERE', 'UTILISATEUR_FINANCIER',
                     'ADMIN_FINANCIER', 'FORMATEUR NC', 'GESTIONNAIRE PATRIMOINE'):
            droits = droits_de_test(role, sm.url)
            if droits:
                AutorisationRole.objects.create(
                    role=role, sous_menu=sm, eglise=None,
                    **{'peut_lire': False, 'peut_creer': False,
                       'peut_modifier': False, 'peut_supprimer': False, **droits})

CATALOGUE = (
    ('Accueil', 1, (
        ('Églises', '/eglises/'), ('Tableau de bord', '/accueil/'),
    )),
    ('Nos répertoires', 2, (
        ('Pasteurs', '/pasteurs/'), ('Invités', '/invites/'), ('Membres', '/membres/'),
        ('Églises Maisons', '/eglises-maisons/'),
    )),
    ('Evènements', 3, (
        ('Naissances', '/naissances/'), ('Sanction', '/disciplines/'),
    )),
    ('Rapports', 4, (
        ('rapport pasteur', '/rapports/pasteur/'),
    )),
    ('Parcours spirituel', 6, (
        ('Cours de baptême', '/cours-baptemes/'),
        ('Synthèse invités & parcours', '/rapports/parcours-spirituel/'),
    )),
    ('Finance', 7, (
        ('Trésorerie', '/finance/'), ('Cumul global', '/finance/globale/'),
        ('Rapport par église (PDF)', '/rapports/finances/eglises/pdf/'),
        ('Rapport par type (PDF)', '/rapports/finances/types/pdf/'),
        ('Types d\'entrée', '/finance/types-entree/'), ('Types de sortie', '/finance/types-sortie/'),
        ('Engagements', '/finance/engagements/'),
        ('Réservations de salles', '/finance/reservations/'),
        ('Récapitulatif des salles', '/finance/reservations/recapitulatif/'),
        ('Prix de location', '/finance/prix-location/'),
    )),
)


def installer_menus_et_droits(avec_droits=True):
    for ordre, (nom_menu, ordre_menu, sous_menus) in enumerate(CATALOGUE, start=1):
        menu = Menus.objects.create(nom=nom_menu, icon='*', ordre=ordre_menu)
        for i, (nom, url) in enumerate(sous_menus, start=1):
            SousMenu.objects.create(menu=menu, nom=nom, url=url, ordre=i)
    if avec_droits:
        cocher_droits_de_test()
