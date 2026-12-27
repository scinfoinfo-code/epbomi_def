# monapp/context_processors.py
from django.conf import settings
from django.core.cache import cache
from django.db.models import Prefetch

from .models import Eglise, Menus, Profil, SousMenu
from .permissions import (
    URLS_ADMIN_GLOBAL, droits_pour_chemin, est_admin_global, est_lecture_seule,
    ids_sous_menus_lisibles, peut_editer_droits, peut_gerer_comptes,
)

def inactivite_context(request):
    """Délai d'inactivité (secondes) lu par static/AppInvite/inactivite.js.

    Même valeur que celle appliquée côté serveur : SESSION_COOKIE_AGE.
    """
    return {'delai_inactivite': settings.SESSION_COOKIE_AGE}

def menus_context(request):
    """Menu latéral : un sous-menu s'affiche si le PROFIL a le droit « Lire » dessus
    (table AutorisationRole, écran « Droits par profil »). Admin église, Utilisateur et
    superutilisateur voient tous les menus actifs ; l'Opérateur mobile n'en voit aucun."""
    menus = Menus.objects.filter(actif=True)
    user = getattr(request, 'user', None)
    # Sous-menus réservés à l'administrateur global : jamais affichés aux autres profils
    # (Admin église compris).
    masques = () if (user is None or est_admin_global(user)) else URLS_ADMIN_GLOBAL
    if user and user.is_authenticated:
        profil = getattr(user, 'profil', None)
        if profil and not user.is_superuser and not profil.acces_complet:
            if profil.role == Profil.ROLE_OPERATEUR_MOBILE:
                return {'menus': Menus.objects.none()}
            ids = ids_sous_menus_lisibles(profil)
            if not ids:
                return {'menus': Menus.objects.none()}
            menus = Menus.objects.filter(
                actif=True, sous_menus__in=ids,
            ).distinct().order_by('ordre').prefetch_related(
                Prefetch('sous_menus', queryset=SousMenu.objects.filter(
                    pk__in=ids, actif=True).exclude(url__in=masques).order_by('ordre'))
            )
            return {'menus': menus}
    menus = menus.prefetch_related(
        Prefetch('sous_menus', queryset=SousMenu.objects.filter(actif=True).exclude(url__in=masques))
    )
    return {'menus': menus.order_by('ordre')}


def eglise_context(request):
    """Affiche l'église rattachée ou, pour l'Utilisateur global, l'église active."""
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return {'eglise_nom_affiche': 'EGLISE CENTRALE'}
    contexte = {
        # Liens « Gérer les utilisateurs » et « Droits par profil » du menu latéral.
        'peut_gerer_comptes': peut_gerer_comptes(user),
        'peut_editer_droits': peut_editer_droits(user),
    }
    if user.is_superuser:
        contexte['eglise_nom_affiche'] = 'MISSION INTERNATIONAL'
        return contexte
    profil = getattr(user, 'profil', None)
    if profil and profil.role == Profil.ROLE_UTILISATEUR:
        eglise_id = request.session.get('eglise_active_id')
        eglise_active = Eglise.objects.filter(pk=eglise_id).first() if eglise_id else None
        contexte.update({
            'peut_choisir_eglise': True,
            'eglises_actives': Eglise.objects.order_by('nom_eglise'),
            'eglise_active_id': eglise_active.pk if eglise_active else '',
            'eglise_active': eglise_active,
            'eglise_nom_affiche': eglise_active.nom_eglise if eglise_active else 'CHOISIR UNE ÉGLISE',
            'role_courant': profil.role,
            'role_libelle': profil.get_role_display(),
        })
        return contexte
    if profil and profil.role in Profil.ROLES_GLOBAUX:
        nom = 'TOUTES LES ÉGLISES'
    else:
        nom = profil.eglise.nom_eglise if profil and profil.eglise else 'ÉGLISE NON CONFIGURÉE'
    contexte.update({
        'eglise_nom_affiche': nom,
        'role_courant': profil.role if profil else '',
        'role_libelle': profil.get_role_display() if profil else '',
    })
    if profil and not profil.acces_complet and profil.role != Profil.ROLE_OPERATEUR_MOBILE:
        droits = droits_pour_chemin(profil, request.path)
        lecture_seule = est_lecture_seule(profil, droits)
        contexte.update({
            # Droits du profil sur la page courante (None hors sous-menu) : les gabarits
            # peuvent écrire {% if droit_page.creer %}...{% endif %}.
            'droit_page': droits,
            # Lecture seule : masque créer / modifier / supprimer + barre « Exporter / Imprimer ».
            'lecture_seule': lecture_seule,
            'barre_export': lecture_seule,
            # Écriture partielle : seuls les boutons non autorisés sont masqués.
            'masquer_creer': not lecture_seule and not (droits.creer if droits else False),
            'masquer_modifier': not lecture_seule and not (droits.modifier if droits else False),
            'masquer_supprimer': not lecture_seule and not (droits.supprimer if droits else False),
        })
    return contexte


def pagination_context(request):
    """Page courante d'une liste paginée (voir views.paginer) pour base.html."""
    return {'pagination': getattr(request, '_page_liste', None)}
