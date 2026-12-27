from django.contrib import messages
from django.shortcuts import redirect, render

from .models import Eglise, Profil
from .utils import CLE_SESSION_PROGRAMME
from .permissions import (
    NOMS_ACCUEIL, NOMS_COMMUNS, acces_autorise, chemin_reserve_admin_global,
    est_admin_global, page_accueil, tableau_de_bord_autorise,
)


class OperateurAccessMiddleware:
    """Applique les restrictions d'accès propres à chaque profil.

    - OPERATEUR_MOBILE      : uniquement la saisie des invités (interface mobile).
    - ADMIN_EGLISE : CRUD complet dans son église.
    - UTILISATEUR : CRUD complet dans l'église active, choisie dans la barre supérieure.
    - superutilisateur : pas de restriction de rôle.
    - TOUS LES AUTRES PROFILS : droits Lire / Créer / Modifier / Supprimer par sous-menu,
      réglés PAR PROFIL (table AutorisationRole, écran « Droits par profil »). Voir
      permissions.acces_autorise.
    """

    # URLs purement techniques, jamais soumises aux restrictions par rôle ni à la
    # redirection « mot de passe à changer » (sinon le ping serait détourné vers
    # une page HTML pour les opérateurs mobiles, etc.).
    URLS_SANS_RESTRICTION = {'session_ping'}
    URLS_SANS_EGLISE_ACTIVE = {
        'session_ping', 'deconnexion', 'changer_mot_de_passe_obligatoire',
        'selection_eglise_active',
        'operateur_create', 'operateur_list', 'operateur_update',
        'operateur_toggle_active', 'droits_profils',
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Performance : le profil ET son église sont chargés en une seule requête et
        # mis en cache sur l'utilisateur (avant : 1 requête pour le profil, puis 1 de plus
        # pour l'église à chaque appel de `profil.eglise` dans les vues et les menus).
        user = getattr(request, 'user', None)
        if user is not None and user.is_authenticated and 'profil' not in user._state.fields_cache:
            profil = Profil.objects.select_related('eglise').filter(user_id=user.pk).first()
            if profil is not None:
                user.profil = profil
        return self.get_response(request)

    # Pages de saisie d'un invité : la mémoire du programme y est conservée.
    URLS_SAISIE_INVITE = {'invite_create', 'invite_create_alluser', 'session_ping'}

    def process_view(self, request, view_func, view_args, view_kwargs):
        url_name = request.resolver_match.url_name if request.resolver_match else None
        # Saisie en série des invités : dès que l'utilisateur ouvre une autre page
        # (liste, menu, etc.), le programme mémorisé est oublié.
        if (request.method == 'GET' and url_name not in self.URLS_SAISIE_INVITE
                and CLE_SESSION_PROGRAMME in request.session):
            request.session.pop(CLE_SESSION_PROGRAMME, None)
        if not request.user.is_authenticated:
            return None
        profil = getattr(request.user, 'profil', None)
        if url_name in self.URLS_SANS_RESTRICTION:
            return None
        if profil is None or request.user.is_superuser:
            return None

        if profil.mot_de_passe_a_changer and url_name != 'changer_mot_de_passe_obligatoire':
            return redirect('changer_mot_de_passe_obligatoire')

        role = profil.role

        if role == Profil.ROLE_UTILISATEUR and url_name not in self.URLS_SANS_EGLISE_ACTIVE:
            eglise_id = request.session.get('eglise_active_id')
            if not eglise_id or not Eglise.objects.filter(pk=eglise_id).exists():
                request.session.pop('eglise_active_id', None)
                messages.info(request, "Choisissez une église pour accéder à ses données.")
                return redirect('selection_eglise_active')

        if role == Profil.ROLE_OPERATEUR_MOBILE:
            if url_name not in {
                'connexion', 'connexion_allusers', 'deconnexion',
                'changer_mot_de_passe_obligatoire',
                'invite_create_alluser',
            }:
                messages.error(request, "Accès limité à l'enregistrement des invités.")
                return redirect('invite_create_alluser')
            return None

        # Sous-menus réservés à l'administrateur global (ex. « Ministères & Départements ») :
        # interdits à tous les autres profils, y compris l'Admin église, même par l'adresse.
        if chemin_reserve_admin_global(request.path) and not est_admin_global(request.user):
            messages.error(request, "Cette rubrique est réservée à l'administrateur global.")
            return redirect('accueil')

        if profil.acces_complet:
            return None

        # Profil paramétrable : droits par sous-menu (AutorisationRole).
        if url_name in NOMS_COMMUNS:
            return None
        # Le tableau de bord est un sous-menu comme les autres (« Lire » coché ou non) ;
        # sans ce droit, le profil est envoyé sur son premier sous-menu lisible.
        page = page_accueil(profil)
        if url_name in NOMS_ACCUEIL:
            if tableau_de_bord_autorise(profil):
                return None
            if page:
                return redirect(page)
            return render(request, 'acces_refuse.html', status=403)
        if acces_autorise(profil, url_name, request.path, request.method):
            return None
        return self._refuser(request, url_name, page)

    @staticmethod
    def _refuser(request, url_name, page):
        """Refus d'accès. Si la redirection reviendrait sur la page refusée (ex. premier
        sous-menu dont une sous-page est interdite), on affiche une page 403 au lieu de
        boucler."""
        if url_name in NOMS_ACCUEIL or (
            page and request.path.rstrip('/') == page.rstrip('/')
        ):
            return render(request, 'acces_refuse.html', status=403)
        messages.error(request, "Vous n'êtes pas autorisé à accéder à cette page.")
        return redirect(page or 'accueil')
