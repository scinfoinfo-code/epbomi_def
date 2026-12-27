# -*- coding: utf-8 -*-
"""HISTORIQUE — utilisé UNIQUEMENT par les migrations 0037 et 0041.

Ces migrations ont repris, une seule fois, les règles qui étaient écrites en dur à
l'époque, pour que les bases existantes ne perdent aucun accès. Ce module n'est plus
utilisé par l'application : les droits de chaque profil sont désormais exclusivement
ceux cochés dans « Droits par profil » (table AutorisationRole). NE PAS L'ÉTENDRE :
un nouveau profil (ex. Diaconat) se règle en cochant ses droits dans l'écran, pas ici.


Droits d'origine repris par les migrations (règles écrites en dur à l'époque dans
permissions.py (préfixes d'URL et noms de vues par profil).
"""

LECTURE = {'peut_lire': True}
LECTURE_CREATION = {'peut_lire': True, 'peut_creer': True}
LECTURE_ECRITURE = {'peut_lire': True, 'peut_creer': True, 'peut_modifier': True}
TOUS_LES_DROITS = {
    'peut_lire': True, 'peut_creer': True, 'peut_modifier': True, 'peut_supprimer': True,
}

# Profils alimentés par ce module. Admin église / Utilisateur (accès complet) et
# Opérateur mobile n'ont aucune ligne de droits.
ROLES_INITIALISES = (
    'OPERATEUR_EGLISE', 'UTILISATEUR_MINISTERE', 'UTILISATEUR_EGLISE',
    'UTILISATEUR_FINANCIER', 'ADMIN_FINANCIER',
    'FORMATEUR NC', 'GESTIONNAIRE PATRIMOINE',
)


def _commence_par(url, prefixes):
    url = url or ''
    return any(url == p.rstrip('/') or url.startswith(p) for p in prefixes)


def droits_par_defaut(role, url):
    """Droits d'origine (dict de booléens) du profil `role` sur le sous-menu `url`,
    ou None si le profil n'a aucun droit sur ce sous-menu."""
    if role == 'UTILISATEUR_EGLISE':
        # Lecture seule de toutes les listes de son église, sauf la finance et les comptes.
        if _commence_par(url, ('/finance/', '/rapports/finances/', '/operateurs/')):
            return None
        return LECTURE
    if role == 'UTILISATEUR_MINISTERE':
        return LECTURE_ECRITURE if _commence_par(url, ('/membres/',)) else None
    if role == 'UTILISATEUR_FINANCIER':
        if url in ('/finance/', '/finance/engagements/', '/finance/reservations/'):
            return LECTURE_CREATION
        if url in ('/finance/reservations/recapitulatif/', '/finance/prix-location/'):
            return LECTURE
        return None
    if role == 'ADMIN_FINANCIER':
        if url in (
            '/finance/', '/finance/globale/', '/finance/engagements/',
            '/finance/reservations/', '/finance/reservations/recapitulatif/',
            '/finance/prix-location/',
        ) or _commence_par(url, ('/rapports/finances/',)):
            return LECTURE
        return None
    if role in ('FORMATEUR NC', 'GESTIONNAIRE PATRIMOINE'):
        # Ces profils n'avaient AUCUNE restriction de menu : on conserve leur accès, que
        # l'administrateur peut ensuite réduire dans « Droits par profil ». Le module finance
        # leur était pourtant fermé (même si le menu l'affichait) : aucun droit ici.
        if _commence_par(url, ('/finance/', '/rapports/finances/')):
            return None
        return TOUS_LES_DROITS
    return None


def appliquer_droits_par_defaut(SousMenu, AutorisationRole, AutorisationSousMenu=None,
                                reinitialiser=False, roles=None):
    
    roles = tuple(roles) if roles else ROLES_INITIALISES
    union = {}
    if AutorisationSousMenu is not None and 'OPERATEUR_EGLISE' in roles:
        for a in AutorisationSousMenu.objects.all():
            d = union.setdefault(a.sous_menu_id, dict.fromkeys(TOUS_LES_DROITS, False))
            d['peut_lire'] = d['peut_lire'] or a.peut_lire
            d['peut_creer'] = d['peut_creer'] or a.peut_creer
            d['peut_modifier'] = d['peut_modifier'] or a.peut_modifier
            d['peut_supprimer'] = d['peut_supprimer'] or a.peut_modifier
    total = 0
    has_eglise_scope = any(
        field.name == 'eglise' for field in AutorisationRole._meta.get_fields()
    )
    for sm in SousMenu.objects.filter(actif=True):
        for role in roles:
            if role == 'OPERATEUR_EGLISE':
                droits = union.get(sm.pk) if AutorisationSousMenu is not None else None
            else:
                droits = droits_par_defaut(role, sm.url)
            if not droits or not any(droits.values()):
                continue
            valeurs = {**dict.fromkeys(TOUS_LES_DROITS, False), **droits}
            filtres = {'role': role, 'sous_menu': sm}
            if has_eglise_scope:
                filtres['eglise__isnull'] = True
            existante = AutorisationRole.objects.filter(**filtres).first()
            if existante is None:
                champs = {'eglise': None} if has_eglise_scope else {}
                AutorisationRole.objects.create(
                    role=role, sous_menu=sm, **champs, **valeurs)
                total += 1
            elif reinitialiser:
                for champ, val in valeurs.items():
                    setattr(existante, champ, val)
                existante.save()
                total += 1
    return total
