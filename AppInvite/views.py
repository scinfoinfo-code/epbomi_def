import re
from datetime import date
from datetime import datetime
from django.http import Http404
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.db import transaction
from django.db.models import Q, Prefetch
from django.core.paginator import Paginator
from .form import DroitsProfilForm, CustomUserCreationForm, MotDePasseObligatoireForm, OperateurCreationForm, OperateurUpdateForm, AffectationForm, ChronologieHistoriqueForm, ChronoPastoralForm, DecesForm, DisciplineForm, EgliseForm, EgliseMaisonForm, EnfantAdoptifForm, InviteForm, MembreForm, MinistereAuSeinEgliseForm, MinistereDepartementForm, ParcoursMissionnaireForm, PasteurForm, ResponsableDuChampForm, NaissanceForm, MariageForm, EnfantProtegeForm, EnfantLegitimeForm, VisiteForm, ChampsMissionForm, CoursBaptemeForm, DiscipolatForm, TresorerieForm, TypeEntreeForm, TypeSortieForm
from django.contrib.auth import login, authenticate, logout
from .form import ProgrammeAccueilForm
from .models import ProgrammeAccueil
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.views.decorators.cache import never_cache
from django.utils import timezone
from decimal import Decimal
from django.db.models import Count, DecimalField, F, Sum, Value, Window
from AppInvite.models import ZoneChampsMission, Affectation, ChronoPastoral, Deces, Discipline, Eglise, EgliseMaison, EnfantAdoptif, Menus, MinistereAuSeinEglise, MinistereDepartement, ParcoursMissionnaire, SousMenu, Invite, Membre, Pasteur, ResponsableDuChamp, Naissance, Mariage, EnfantProtege, EnfantLegitime,Visite, ChampsMission, Profil, CoursBapteme, Baptise, Discipolat, Tresorerie, TypeEntree, TypeSortie, Bilan, SessionCoursBapteme, SessionDiscipolat, AutorisationRole
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import DetailView
from django.urls import reverse
from AppInvite.utils import (
    preserve_uploaded_file,
    restore_uploaded_file,
    cleanup_temp_file,
    sauvegarder_ou_signaler,
    tracer_auteur,
    memoriser_programme_invite,
    oublier_programme_invite,
    programme_invite_initial,
    generer_diagramme_circulaire_sexe,
    generer_diagramme_circulaire_sexe_svg,
    generer_pdf_tableau,
)
from django.core.files.storage import default_storage
from functools import wraps
from .permissions import (
    cible_apres_connexion, est_admin_global, droits_du_sous_menu, droits_pour_chemin, gestionnaire_global, peut_editer_droits,
    peut_gerer_comptes,
)
from .securite import (
    cible_referer_sure, connexion_bloquee, effacer_echecs, enregistrer_echec,
    MESSAGE_BLOCAGE,
)


def eglise_connectee(request):
    """Retourne l'église du compte connecté ou l'église active du profil Utilisateur."""
    if request.user.is_superuser:
        return None
    profil = getattr(request.user, 'profil', None)
    if profil and profil.role == Profil.ROLE_UTILISATEUR:
        eglise_id = request.session.get('eglise_active_id')
        return Eglise.objects.filter(pk=eglise_id).first() if eglise_id else None
    return profil.eglise if profil else None


def eglise_de_saisie(request):
    """Église à laquelle rattacher un enregistrement créé par le compte connecté.

    Le superutilisateur peut rester sans église ; les profils d'église et
    l'Utilisateur actif enregistrent toujours dans leur église de travail."""
    eglise = eglise_connectee(request)
    if eglise is None:
        profil = getattr(request.user, 'profil', None)
        eglise = profil.eglise if profil else None
    return eglise


def admin_eglise_required(view_func):
    @wraps(view_func)
    def wrapped_view(request, *args, **kwargs):
        if request.user.is_superuser:
            return view_func(request, *args, **kwargs)
        profil = getattr(request.user, 'profil', None)
        autorise = bool(
            profil and (
                (profil.role == Profil.ROLE_ADMIN_EGLISE and profil.eglise_id)
                or (profil.role == Profil.ROLE_UTILISATEUR and eglise_connectee(request))
            )
        )
        if not autorise:
            messages.error(request, "Cette page est réservée à l'administrateur de l'église.")
            return redirect('accueil')
        return view_func(request, *args, **kwargs)

    return login_required(login_url='connexion')(wrapped_view)


def compte_rattache_a_eglise(view_func):
    """Gestion des comptes d'une église : suppose un profil rattaché à une église.
    Un superutilisateur sans profil (cas courant) est renvoyé vers l'administration
    Django au lieu de provoquer une erreur 500."""
    @wraps(view_func)
    def wrapped_view(request, *args, **kwargs):
        profil = getattr(request.user, 'profil', None)
        if not profil or not profil.eglise_id:
            messages.info(request, "La gestion des comptes d'une église se fait depuis son Admin église, ou ici dans l'administration pour un superutilisateur.")
            return redirect('/admin/')
        return view_func(request, *args, **kwargs)
    return wrapped_view


def gestion_comptes_required(view_func):
    """Créer / modifier les comptes et leur attribuer un profil.

    Réservé à l'Admin église (comptes de SON église), au profil Utilisateur et au
    superutilisateur (comptes de TOUTES les églises). Aucun autre profil n'y a accès."""
    @wraps(view_func)
    def wrapped_view(request, *args, **kwargs):
        if not peut_gerer_comptes(request.user):
            messages.error(
                request,
                "Cette page est réservée à l'administrateur de l'église et au profil Utilisateur.")
            return redirect('accueil')
        if not gestionnaire_global(request.user) and not request.user.profil.eglise_id:
            messages.error(request, "Votre compte n'est rattaché à aucune église.")
            return redirect('accueil')
        return view_func(request, *args, **kwargs)

    return login_required(login_url='connexion')(wrapped_view)


def donnees_de_eglise(queryset, request, champ='eglise'):
    eglise = eglise_connectee(request)
    if eglise is None and request.user.is_superuser:
        return queryset
    if not eglise:
        return queryset.none()
    return queryset.filter(**{champ: eglise.pk if champ == 'pk' else eglise})


def voit_toutes_les_eglises(request):
    """Les invités sont limités à l'église active, sauf pour le superutilisateur."""
    return request.user.is_superuser


def invites_visibles(request):
    """Invités accessibles au compte connecté : toutes les églises pour le profil
    « Utilisateur » / superutilisateur, sinon uniquement ceux de son église."""
    if voit_toutes_les_eglises(request):
        return Invite.objects.all()
    return donnees_de_eglise(Invite.objects.all(), request)


def compter_de_eglise(model, request):
    return donnees_de_eglise(model.objects.all(), request).count()


def objet_de_eglise(model, request, pk):
    return get_object_or_404(donnees_de_eglise(model.objects.all(), request), pk=pk)


def _preparer_pasteur_pere(form, request, champ):
    """Limite la liste des pasteurs (père) à ceux de l'église connectée."""
    form.fields[champ].queryset = donnees_de_eglise(
        Pasteur.objects.order_by('nom_pst', 'prenoms_pst'), request)
    return form


def _preparer_pasteur_pere_verrouille(form, request, champ):
    """Formulaire d'AJOUT d'un enfant ouvert depuis la fiche d'un pasteur (?pasteur=ID) :
    le pasteur est pré-sélectionné ET grisé (non modifiable).

    - `disabled = True` : le navigateur n'envoie pas le champ et Django ignore toute valeur
      postée (impossible de la falsifier) ; c'est `form.initial` qui fait foi à l'enregistrement.
    - on ne verrouille que si le pasteur appartient bien à l'église connectée ;
      sinon le champ reste une liste normale (accès direct au formulaire, sans ?pasteur=).
    """
    _preparer_pasteur_pere(form, request, champ)
    pk = request.GET.get('pasteur', '').strip()
    if pk.isdigit() and form.fields[champ].queryset.filter(pk=int(pk)).exists():
        form.initial[champ] = int(pk)
        form.fields[champ].disabled = True
    return form


def _pasteur_initial(request, champ):
    """Pré-sélectionne le pasteur quand on arrive depuis sa fiche (?pasteur=ID)."""
    pk = request.GET.get('pasteur', '').strip()
    return {champ: int(pk)} if pk.isdigit() else {}


# Boutons « Ajouter » des onglets enfants de la fiche pasteur : le formulaire du pasteur
# est d'abord ENREGISTRÉ (photos comprises), puis on ouvre la saisie de l'enfant.
# Avant, ces boutons étaient de simples liens : en quittant la page, les photos choisies
# (et toute saisie non enregistrée) étaient perdues au retour.
ENFANT_APRES_ENREGISTREMENT = {
    'enfant_legitime': 'enfant_legitime_create',
    'enfant_protege': 'enfant_protege_create',
    'enfant_adoptif': 'enfant_adoptif_create',
}


def _redirection_apres_pasteur(request, pasteur):
    """Où aller après l'enregistrement d'un pasteur : saisie d'un enfant (retour ensuite
    sur la fiche du pasteur), fiche du pasteur pour en ajouter, ou liste."""
    from urllib.parse import quote
    apres = request.POST.get('apres', '')
    fiche = reverse('pasteur_update', args=[pasteur.pk])
    if apres in ENFANT_APRES_ENREGISTREMENT:
        return redirect(
            f"{reverse(ENFANT_APRES_ENREGISTREMENT[apres])}?pasteur={pasteur.pk}&next={quote(fiche)}")
    if apres == 'enfants':
        return redirect(fiche)
    return redirect('pasteur_list')


def _retour(request, defaut):
    """Retourne à la fiche du pasteur (?next=...) sinon à la liste par défaut."""
    from django.utils.http import url_has_allowed_host_and_scheme
    cible = request.GET.get('next') or request.POST.get('next') or ''
    if cible and url_has_allowed_host_and_scheme(cible, allowed_hosts={request.get_host()}):
        return redirect(cible)
    return redirect(defaut)


def verrou_session(request, session, action, lignes_terminees=0):
    """Règle « Terminé = figé » pour les cours de baptême, baptêmes et discipolats.

    - statut « Terminé » (ou inscrits déjà terminés, pour une suppression) :
      modification et suppression impossibles -> message d'erreur, retourne True ;
      l'appelant redirige.
    - pas encore terminé : on laisse faire, mais en affichage (GET) un message
      d'avertissement prévient que l'opération touche un enregistrement en cours.
    `action` vaut « modifier » ou « supprimer »."""
    if session.statut == 'TERMINE':
        messages.error(
            request,
            f"« {session.libelle} » est terminé : il ne peut plus être modifié ni supprimé.")
        return True
    if action == 'supprimer' and lignes_terminees:
        messages.error(
            request,
            f"Suppression impossible : « {session.libelle} » contient {lignes_terminees} inscrit(s) "
            f"déjà terminé(s).")
        return True
    if request.method == 'GET':
        if action == 'supprimer':
            messages.warning(
                request,
                f"Attention : « {session.libelle} » n'est pas encore terminé ({session.get_statut_display()}). "
                f"Sa suppression est définitive et efface aussi ses inscriptions.")
        else:
            messages.warning(
                request,
                f"Attention : « {session.libelle} » n'est pas encore terminé ({session.get_statut_display()}). "
                f"Une fois le statut « Terminé » enregistré, il ne pourra plus être modifié ni supprimé.")
    return False


def effectifs_par_sexe(queryset):
    """(total, hommes, femmes) de la liste FILTRÉE (toutes pages confondues), en UNE
    seule requête. Le total est réutilisé par la pagination (pas de second COUNT).
    Accepte les deux codages du sexe : « M/F » (invités) et « Masculin/Féminin » (membres)."""
    r = queryset.order_by().aggregate(
        total=Count('pk'),
        hommes=Count('pk', filter=Q(sexe__in=('M', 'Masculin'))),
        femmes=Count('pk', filter=Q(sexe__in=('F', 'Féminin'))),
    )
    return r['total'], r['hommes'], r['femmes']


def _preparer_pasteur_tete(form, request):
    """Pasteurs proposés : ceux de l'église connectée + ceux déjà responsables d'un
    ministère / département (pour que la reprise automatique soit toujours valide)."""
    responsables = MinistereDepartement.objects.filter(pasteur__isnull=False).values('pasteur_id')
    form.fields['pasteur_tete'].queryset = Pasteur.objects.filter(
        Q(pk__in=donnees_de_eglise(Pasteur.objects.all(), request).values('pk')) |
        Q(pk__in=responsables)
    ).order_by('nom_pst', 'prenoms_pst')
    return form


def _pasteurs_des_ministeres():
    """{id du ministère / département: [id du pasteur responsable, son nom]} pour la
    reprise automatique côté navigateur."""
    return {
        str(m.pk): [m.pasteur_id, str(m.pasteur)]
        for m in MinistereDepartement.objects.filter(pasteur__isnull=False).select_related('pasteur')
    }


def enfants_du_pasteur(pasteur):
    """Le pasteur est le PÈRE ; ses enfants (FILS) sont regroupés par type."""
    return {
        'enfants_legitimes': EnfantLegitime.objects.filter(pasteur=pasteur).order_by('date_nais'),
        'enfants_proteges': EnfantProtege.objects.filter(pasteur=pasteur).order_by('date_nais'),
        'enfants_adoptifs': EnfantAdoptif.objects.filter(pasteur=pasteur).order_by('date_nais'),
    }


def is_admin_financier(request):
    """True pour le compte Admin-financier (voit les finances de toutes
    les églises) ou pour un superutilisateur."""
    if request.user.is_superuser:
        return True
    profil = getattr(request.user, 'profil', None)
    return bool(profil and profil.role == Profil.ROLE_ADMIN_FINANCIER)


def admin_financier_required(view_func):
    @wraps(view_func)
    def wrapped_view(request, *args, **kwargs):
        if not is_admin_financier(request):
            messages.error(request, "Cette page est réservée à l'administrateur financier.")
            return redirect('accueil')
        return view_func(request, *args, **kwargs)

    return login_required(login_url='connexion')(wrapped_view)


ROLES_FINANCE_EGLISE = (
    Profil.ROLE_ADMIN_EGLISE, Profil.ROLE_UTILISATEUR_FINANCIER, Profil.ROLE_UTILISATEUR,
)


def peut_creer_type_finance(request):
    """Créer un type d'entrée / de sortie depuis la saisie : profils ayant le droit « Créer »
    sur la trésorerie (par défaut Admin église et Utilisateur financier) et superutilisateur."""
    return a_le_droit(request, 'creer', '/finance/')


def finance_cumul_required(view_func):
    """Cumul des finances : Admin-financier / superutilisateur (toutes les
    églises) et Admin église (sa propre église uniquement)."""
    @wraps(view_func)
    def wrapped_view(request, *args, **kwargs):
        profil = getattr(request.user, 'profil', None)
        if is_admin_financier(request) or (
            profil and profil.role == Profil.ROLE_ADMIN_EGLISE and profil.eglise_id
        ) or (
            profil and profil.role == Profil.ROLE_UTILISATEUR and eglise_connectee(request)
        ):
            return view_func(request, *args, **kwargs)
        messages.error(request, "Cette page est réservée à l'administrateur de l'église et à l'administrateur financier.")
        return redirect('accueil')

    return login_required(login_url='connexion')(wrapped_view)

LISTE_PAR_PAGE = 50
LISTE_MAX_TOUT = 20000  # plafond de lignes pour ?tout=1 (évite de saturer la mémoire)


def paginer(request, elements, par_page=LISTE_PAR_PAGE, total=None):
    """Découpe une liste en pages de `par_page` lignes.

    Évite d'envoyer des milliers de lignes d'un coup au navigateur (pages
    lourdes et lentes). `?tout=1` renvoie la liste complète : utilisé par
    l'export Excel. La page obtenue est mémorisée sur la requête pour que
    base.html affiche les boutons de navigation (voir context_processors).
    """
    if hasattr(elements, 'ordered') and not elements.ordered:
        elements = elements.order_by('pk')  # ordre stable, sinon les pages se chevauchent
    if request.GET.get('tout'):
        if total is None:
            total = len(elements) if isinstance(elements, (list, tuple)) else elements.count()
        taille = max(min(total, LISTE_MAX_TOUT), 1)
    else:
        taille = par_page
    paginator = Paginator(elements, taille)
    if total is not None:
        paginator.__dict__['count'] = total   # total déjà connu : évite un second COUNT(*)
    page = paginator.get_page(request.GET.get('page'))
    request._page_liste = page
    return page


def _query_sans_page(request):
    """Filtres de la requête courante SANS le numéro de page : sert à ouvrir
    l'état imprimable avec exactement les mêmes critères que la liste affichée."""
    params = request.GET.copy()
    params.pop('page', None)
    params.pop('tout', None)
    return params.urlencode()


def finance_access_required(view_func):
    """Lecture du module finance : le PROFIL doit avoir le droit « Lire » sur le sous-menu
    de la page (grille « Droits par profil ») et être dans le périmètre d'une église.
    Admin église et Utilisateur ont les droits complets; ce dernier choisit l'église active.
    L'Admin-financier / superutilisateur lisent les finances de toutes les églises."""
    @wraps(view_func)
    def wrapped_view(request, *args, **kwargs):
        if is_admin_financier(request):
            return view_func(request, *args, **kwargs)
        profil = getattr(request.user, 'profil', None)
        if profil and profil.role == Profil.ROLE_UTILISATEUR and eglise_connectee(request):
            return view_func(request, *args, **kwargs)
        droits = droits_pour_chemin(profil, request.path) if profil else None
        if not profil or not eglise_connectee(request) or not (droits and droits.lire):
            messages.error(
                request,
                "Votre profil n'est pas autorisé à consulter le module finance."
            )
            return redirect('accueil')
        return view_func(request, *args, **kwargs)

    return login_required(login_url='connexion')(wrapped_view)


def a_le_droit(request, action, url_sous_menu):
    """True si le PROFIL connecté a le droit `action` sur le sous-menu `url_sous_menu`
    (superutilisateur : toujours ; l'Utilisateur doit choisir une église active)."""
    if request.user.is_superuser:
        return True
    profil = getattr(request.user, 'profil', None)
    if not profil or not eglise_connectee(request):
        return False
    if profil.acces_complet:
        return True
    droits = droits_du_sous_menu(profil, url_sous_menu)
    return bool(droits and droits.peut(action))


def droit_requis(action, url_sous_menu):
    """Exige le droit `action` (lire, creer, modifier, supprimer) du PROFIL sur le sous-menu
    `url_sous_menu` (grille « Droits par profil »). Le compte doit aussi être rattaché à
    une église (les données sont celles de son église), sauf le superutilisateur.

    Remplace les anciens contrôles de rôle écrits en dur (Admin église / Financier) : par
    défaut les droits d'origine donnent le même résultat, mais ils se règlent maintenant
    par profil."""
    def decorateur(view_func):
        @wraps(view_func)
        def wrapped_view(request, *args, **kwargs):
            if not a_le_droit(request, action, url_sous_menu):
                messages.error(request, "Votre profil n'est pas autorisé à effectuer cette action.")
                return redirect('accueil')
            return view_func(request, *args, **kwargs)

        return login_required(login_url='connexion')(wrapped_view)

    return decorateur


def finance_saisie_required(view_func):
    """Enregistrement d'un mouvement dans l'église active ou rattachée."""
    @wraps(view_func)
    def wrapped_view(request, *args, **kwargs):
        if request.user.is_superuser:
            return view_func(request, *args, **kwargs)
        profil = getattr(request.user, 'profil', None)
        if not profil or profil.role not in ROLES_FINANCE_EGLISE or not eglise_connectee(request):
            messages.error(request, "Vous n'êtes pas autorisé à saisir des opérations financières.")
            return redirect('accueil')
        return view_func(request, *args, **kwargs)

    return login_required(login_url='connexion')(wrapped_view)


def is_admin_eglise(request):
    profil = getattr(request.user, 'profil', None)
    return bool(
        profil and (
            (profil.role == Profil.ROLE_ADMIN_EGLISE and profil.eglise_id)
            or (profil.role == Profil.ROLE_UTILISATEUR and eglise_connectee(request))
        )
    )


def membres_visibles(request):
    """Membres visibles par le compte connecté : ceux de son église ; pour un
    Utilisateur_Ministère, uniquement ceux de SON ministère."""
    membres = donnees_de_eglise(Membre.objects.all(), request)
    profil = getattr(request.user, 'profil', None)
    if profil and not request.user.is_superuser and profil.role == Profil.ROLE_UTILISATEUR_MINISTERE:
        if not profil.ministere_id:
            return membres.none()
        return membres.filter(ministere_abrege=profil.ministere.ministere_abrege)
    return membres


def _ministere_impose(request):
    """Code du ministère imposé à un Utilisateur_Ministère (None pour les autres)."""
    profil = getattr(request.user, 'profil', None)
    if (profil and not request.user.is_superuser
            and profil.role == Profil.ROLE_UTILISATEUR_MINISTERE and profil.ministere_id):
        return profil.ministere.ministere_abrege
    return None


def _verrouiller_ministere(request, form):
    """L'Utilisateur_Ministère ne choisit pas le ministère : il est imposé."""
    if _ministere_impose(request):
        form.fields.pop('ministere_abrege', None)
    return form


def _eglise_ids_filtrees(request):
    """Identifiants d'églises demandés dans ?eglise=... (valeurs invalides ignorées)."""
    return [int(v) for v in request.GET.getlist('eglise') if v.strip().isdigit()]


def mouvements_finance_visibles(request):
    """Restreint les mouvements de trésorerie visibles : toutes les
    églises pour l'Admin-financier/superutilisateur, uniquement la sienne
    pour un Admin église."""
    qs = Tresorerie.objects.select_related('eglise', 'type_entree', 'type_sortie')
    if is_admin_financier(request):
        return qs
    eglise = eglise_connectee(request)
    if not eglise:
        return qs.none()
    return qs.filter(eglise=eglise)

def pasteur_access_required(view_func):
    @wraps(view_func)
    def wrapped_view(request, *args, **kwargs):
        eglise = eglise_connectee(request)
        profil = getattr(request.user, 'profil', None)
        utilisateur_global = bool(
            profil and profil.role == Profil.ROLE_UTILISATEUR and eglise
        )
        admin_eglise = bool(
            profil and profil.role == Profil.ROLE_ADMIN_EGLISE and eglise
        )
        if (not request.user.is_superuser and not utilisateur_global
                and not admin_eglise
                and (not eglise or eglise.typeEglise != 'Eglise centrale')):
            messages.error(
                request,
                "Vous n'êtes pas autorisé à accéder aux données des pasteurs."
            )
            return redirect('accueil')
        return view_func(request, *args, **kwargs)

    return wrapped_view


def pasteur_introuvable_redirige(view_func):
    """Remplace la page technique « 404 – Aucun objet Pasteur ne correspond à cette requête »
    par un message clair et un retour à la liste, quand le pasteur demandé n'existe pas
    ou n'appartient pas à l'église connectée."""
    @wraps(view_func)
    def wrapped_view(request, *args, **kwargs):
        try:
            return view_func(request, *args, **kwargs)
        except Http404:
            messages.error(
                request,
                "Ce pasteur est introuvable : il n'existe pas ou n'appartient pas à votre église."
            )
            return redirect('pasteur_list')

    return wrapped_view


def acces_centrale_ou_superuser(message, view_func=None):
    def decorator(view):
        @wraps(view)
        def wrapped_view(request, *args, **kwargs):
            eglise = eglise_connectee(request)
            if not request.user.is_authenticated:
                return redirect('connexion')
            profil = getattr(request.user, 'profil', None)
            utilisateur_global = bool(profil and profil.role == Profil.ROLE_UTILISATEUR)
            if not request.user.is_superuser and not utilisateur_global and (
                not eglise or eglise.typeEglise != 'Eglise centrale'
            ):
                messages.error(request, message)
                return redirect('accueil')
            return view(request, *args, **kwargs)

        return wrapped_view

    return decorator(view_func) if view_func else decorator


def acces_centrale_ou_eglise(message):
    """Autorise le centre, le superutilisateur et l'Admin église dans son église."""
    def decorator(view):
        @wraps(view)
        def wrapped_view(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect('connexion')
            eglise = eglise_connectee(request)
            profil = getattr(request.user, 'profil', None)
            admin_eglise = bool(
                profil and profil.role == Profil.ROLE_ADMIN_EGLISE and profil.eglise_id
            )
            utilisateur = bool(
                profil and profil.role == Profil.ROLE_UTILISATEUR and eglise
            )
            if not request.user.is_superuser and not admin_eglise and not utilisateur and (
                not eglise or eglise.typeEglise != 'Eglise centrale'
            ):
                messages.error(request, message)
                return redirect('accueil')
            return view(request, *args, **kwargs)

        return wrapped_view

    return decorator



# Create your views here.()
def inscription(request):
    if request.method == 'POST':
        form = CustomUserCreationForm(request.POST)
        if form.is_valid():
            # je crée le user et je l'enregistre
            user = form.save(commit=False)
            user.is_active = False  # Désactive le compte jusqu'à ce qu'il soit activé par un administrateur
            user.save()
            profil, _ = Profil.objects.get_or_create(user=user)
            profil.eglise = form.cleaned_data['eglise']
            profil.mot_de_passe_a_changer = True
            profil.save(update_fields=['eglise', 'mot_de_passe_a_changer'])
            messages.success(request, 'Inscription réussie. En attente d''activation du compte cela peut prendre 5minutes.')
            return redirect('attente_activation')
    else:
        form = CustomUserCreationForm()
    return render(request, 'inscription.html', {'form': form})


def _comptes_geres(request):
    """Comptes (profils) que l'utilisateur connecté peut gérer, hors lui-même.

    * Admin église : les comptes de SON église (profils créables par lui).
    * Utilisateur / superutilisateur : les comptes de TOUTES les églises (filtre ?eglise=).
    Les superutilisateurs se gèrent dans l'administration Django."""
    base = Profil.objects.select_related('user', 'ministere', 'eglise').exclude(
        user__is_superuser=True)
    if gestionnaire_global(request.user):
        comptes = base.exclude(user=request.user)
        eglise_id = request.GET.get('eglise', '')
        if eglise_id.isdigit():
            comptes = comptes.filter(eglise_id=int(eglise_id))
        return comptes
    profil_admin = request.user.profil
    return base.filter(
        role__in=[code for code, _ in Profil.ROLES_CREABLES_PAR_ADMIN_EGLISE],
        eglise_id=profil_admin.eglise_id,
    ).exclude(pk=profil_admin.pk)


def _eglise_des_comptes(request):
    """Église imposée pour les formulaires de comptes (None = le formulaire la demande)."""
    if gestionnaire_global(request.user):
        return None
    return request.user.profil.eglise


@gestion_comptes_required
def operateur_create(request):
    globale = gestionnaire_global(request.user)
    form = OperateurCreationForm(
        request.POST or None, eglise=_eglise_des_comptes(request), globale=globale)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            user = form.save(commit=False)
            user.is_active = True
            user.save()
            role_choisi = form.cleaned_data['profil_role']
            Profil.objects.create(
                user=user,
                role=role_choisi,
                eglise=form.cleaned_data.get('eglise') if globale else request.user.profil.eglise,
                ministere=form.cleaned_data.get('ministere') if role_choisi == Profil.ROLE_UTILISATEUR_MINISTERE else None,
                nom_complet=user.get_full_name(),
                mot_de_passe_a_changer=True,
            )
        messages.success(request, "Le compte a été créé avec son profil.")
        return redirect('operateur_list')
    return render(request, 'operateur_form.html', {
        'form': form,
        'eglise': _eglise_des_comptes(request),
        'globale': globale,
        'peut_editer_droits': peut_editer_droits(request.user),
    })


@gestion_comptes_required
def operateur_list(request):
    globale = gestionnaire_global(request.user)
    operateurs = _comptes_geres(request).order_by('-pk')
    return render(request, 'operateur_list.html', {
        'operateurs': paginer(request, operateurs),
        'eglise': _eglise_des_comptes(request),
        'globale': globale,
        'eglises': Eglise.objects.order_by('nom_eglise') if globale else None,
        'eglise_filtre': request.GET.get('eglise', ''),
    })


@gestion_comptes_required
def operateur_update(request, pk):
    globale = gestionnaire_global(request.user)
    operateur = get_object_or_404(_comptes_geres(request), pk=pk)
    form = OperateurUpdateForm(
        request.POST or None, instance=operateur.user,
        eglise=_eglise_des_comptes(request) or operateur.eglise, globale=globale)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, "Le compte a été modifié.")
        return redirect('operateur_list')
    return render(request, 'operateur_edit.html', {
        'form': form,
        'operateur': operateur,
        'globale': globale,
        'peut_editer_droits': peut_editer_droits(request.user),
    })


@gestion_comptes_required
def operateur_toggle_active(request, pk):
    if request.method != 'POST':
        return redirect('operateur_list')
    operateur = get_object_or_404(_comptes_geres(request), pk=pk)
    operateur.user.is_active = not operateur.user.is_active
    operateur.user.save(update_fields=['is_active'])
    messages.success(request, "Le compte a été mis à jour.")
    return redirect('operateur_list')


@login_required(login_url='connexion')
def droits_profils(request):
    if not peut_gerer_comptes(request.user):
        messages.error(request, "Cette page est réservée à l'administrateur de l'église et au profil Utilisateur.")
        return redirect('accueil')
    globale = peut_editer_droits(request.user)
    profil = getattr(request.user, 'profil', None)
    eglise_droits = None if globale else profil.eglise
    roles_visibles = Profil.ROLES if globale else Profil.ROLES_CREABLES_PAR_ADMIN_EGLISE
    codes_visibles = {code for code, _ in roles_visibles}
    codes_parametrables = [
        code for code, _ in Profil.ROLES_PARAMETRABLES if code in codes_visibles
    ]
    role_defaut = codes_parametrables[0]
    role = request.POST.get('role') or request.GET.get('role') or role_defaut
    if role not in codes_visibles:
        messages.error(request, "Vous ne pouvez pas gérer les droits de ce profil.")
        return redirect(f"{reverse('droits_profils')}?role={role_defaut}")
    parametrable = role in codes_parametrables
    modifiable = globale or bool(
        profil and profil.role == Profil.ROLE_ADMIN_EGLISE and profil.eglise_id
    )
    form = None
    if parametrable:
        if request.method == 'POST':
            if request.POST.get('action') == 'reinitialiser':
                # Seule une personnalisation d'église peut être retirée : l'église retombe
                # alors sur les droits globaux cochés par l'administrateur. Il n'existe
                # aucun « droit d'origine » écrit dans le code.
                if not eglise_droits:
                    messages.error(request, "Il n'y a pas de droits par défaut à rétablir : les droits sont ceux que vous cochez.")
                    return redirect(f"{reverse('droits_profils')}?role={role}")
                AutorisationRole.objects.filter(role=role, eglise=eglise_droits).delete()
                messages.success(request, "La personnalisation de cette église est retirée : les droits globaux du profil s'appliquent de nouveau.")
                return redirect(f"{reverse('droits_profils')}?role={role}")
            form = DroitsProfilForm(
                request.POST, role=role, eglise=eglise_droits, modifiable=modifiable)
            if form.is_valid():
                with transaction.atomic():
                    form.save()
                messages.success(request, "Les droits de ce profil ont été enregistrés.")
                return redirect(f"{reverse('droits_profils')}?role={role}")
        else:
            form = DroitsProfilForm(
                role=role, eglise=eglise_droits, modifiable=modifiable)
    return render(request, 'droits_profils.html', {
        'roles': roles_visibles,
        'role': role,
        'role_libelle': dict(Profil.ROLES)[role],
        'parametrable': parametrable,
        'acces_complet': role in Profil.ROLES_ACCES_COMPLET,
        'form': form,
        'modifiable': modifiable,
        'portee_droits': "toutes les églises" if globale else profil.eglise.nom_eglise,
        'eglise_droits': eglise_droits,
        'reinitialisable': bool(eglise_droits and AutorisationRole.objects.filter(
            role=role, eglise=eglise_droits,
        ).exists()),
    })


@login_required(login_url='connexion')
def changer_mot_de_passe_obligatoire(request):
    if request.user.is_superuser:
        return redirect('accueil')
    if request.method == 'POST':
        form = MotDePasseObligatoireForm(request.user, request.POST)
        if form.is_valid():
            form.save()
            profil = getattr(request.user, 'profil', None)
            if profil:
                profil.mot_de_passe_a_changer = False
                profil.save(update_fields=['mot_de_passe_a_changer'])
            messages.success(request, 'Votre mot de passe a été modifié.')
            if profil and profil.role == Profil.ROLE_OPERATEUR_MOBILE:
                return redirect('invite_create_alluser')
            return redirect(cible_apres_connexion(profil) if profil else 'accueil')
    else:
        form = MotDePasseObligatoireForm(request.user)
    return render(request, 'changer_mot_de_passe.html', {'form': form})


@login_required(login_url='connexion')
def selection_eglise_active(request):
    profil = getattr(request.user, 'profil', None)
    if not profil or profil.role != Profil.ROLE_UTILISATEUR:
        messages.error(request, "La sélection d'église est réservée au profil Utilisateur.")
        return redirect('accueil')
    if request.method == 'POST':
        eglise_id = request.POST.get('eglise_id', '').strip()
        if not eglise_id:
            request.session.pop('eglise_active_id', None)
            messages.info(request, "Aucune église active n'est sélectionnée.")
        elif not eglise_id.isdigit():
            messages.error(request, "Veuillez sélectionner une église valide.")
        else:
            eglise = Eglise.objects.filter(pk=int(eglise_id)).first()
            if eglise is None:
                messages.error(request, "L'église sélectionnée n'existe pas.")
            else:
                request.session['eglise_active_id'] = eglise.pk
                messages.success(request, f"Église active : {eglise.nom_eglise}.")
        return redirect(cible_referer_sure(request, reverse('accueil')))
    return render(request, 'selection_eglise_active.html', {
        'eglises': Eglise.objects.order_by('nom_eglise'),
        'eglise_active': eglise_connectee(request),
    })



def connexion(request):
    if request.method =='POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        if connexion_bloquee(request, username):
            messages.error(request, MESSAGE_BLOCAGE)
            return render(request, 'connexion.html', {'eglises': Eglise.objects.order_by('nom_eglise')})
        user = authenticate(request, username=username, password=password)
        if user is not None:
            effacer_echecs(request, username)
            profil = getattr(user, 'profil', None)
            compte_global = bool(profil and profil.role in Profil.ROLES_GLOBAUX)
            if not user.is_superuser and not compte_global and (profil is None or profil.eglise_id is None):
                messages.error(request, "Votre compte n'est associé à aucune église. Contactez l'administrateur.")
                return render(request, 'connexion.html', {'eglises': Eglise.objects.order_by('nom_eglise')})
            if profil and profil.role == Profil.ROLE_UTILISATEUR_MINISTERE and not profil.ministere_id and not user.is_superuser:
                messages.error(request, "Votre compte n'est rattaché à aucun ministère. Contactez l'administrateur de votre église.")
                return render(request, 'connexion.html', {'eglises': Eglise.objects.order_by('nom_eglise')})
            login(request, user)
            if profil and profil.role == Profil.ROLE_UTILISATEUR:
                request.session.pop('eglise_active_id', None)
            if profil and profil.mot_de_passe_a_changer:
                return redirect('changer_mot_de_passe_obligatoire')
            if profil and profil.role == Profil.ROLE_OPERATEUR_MOBILE:
                request.session['username_connecte'] = profil.nom_affichage()
                request.session['eglise_alluser_id'] = profil.eglise_id
                return redirect('invite_create_alluser')
            if profil and not user.is_superuser:
                return redirect(cible_apres_connexion(profil))
            return redirect('accueil')
        else:
            enregistrer_echec(request, username)
            messages.error(request, 'Nom d\'utilisateur ou mot de passe incorrect !!')
    return render(request, 'connexion.html', {'eglises': Eglise.objects.order_by('nom_eglise')})

@login_required(login_url='connexion')
def accueil(request):
    # Menus du site (filtrés et triés comme avant)
    # Même menu latéral que sur les autres pages (droits du profil + rubriques réservées à l'admin global)
    from .context_processors import menus_context
    menus = menus_context(request)['menus']
    eglises = donnees_de_eglise(Eglise.objects.all(), request, champ='pk')
    acces_central = request.user.is_superuser or (
        eglise_connectee(request) is not None and
        eglise_connectee(request).typeEglise == 'Eglise centrale'
    )

    nb_eglises = eglises.count()
    nb_invites = compter_de_eglise(Invite, request)
    nb_membres = compter_de_eglise(Membre, request)
    nb_pasteurs = compter_de_eglise(Pasteur, request) if acces_central else 0
    nb_affectations = compter_de_eglise(Affectation, request)
    nb_chronos = compter_de_eglise(ChronoPastoral, request)
    nb_ministeres = compter_de_eglise(MinistereAuSeinEglise, request)

    stats = [
        {"label": "Églises au total", "value": nb_eglises,  "color": "primary", "icon": "bi-building"},
        {"label": "Invités",           "value": nb_invites,  "color": "info",    "icon": "bi-person-plus"},
        {"label": "Membres",           "value": nb_membres,  "color": "primary", "icon": "bi-people"},
    ]
    if acces_central:
        stats.extend([
            {"label": "Affectations",      "value": nb_affectations, "color": "success", "icon": "bi-arrow-left-right"},
            {"label": "Chronos pastoraux", "value": nb_chronos, "color": "info", "icon": "bi-clock-history"},
        ])

    # ----- Répartition Hommes / Femmes des membres -----
    membres_eglise = donnees_de_eglise(Membre.objects.all(), request)
    hommes = membres_eglise.filter(sexe='Masculin').count()
    femmes = membres_eglise.filter(sexe='Féminin').count()

    # ----- Nos répertoires (mêmes cartes que le tableau de bord "Epbomi gestion église") -----
    cartes_repertoires = [
        {"title": "Membres",                          "icon": "bi-people-fill",         "count": nb_membres,
         "url": reverse('membre_list'), "desc": "Membres enregistrés"},
        {"title": "Invités",                          "icon": "bi-person-plus-fill",    "count": nb_invites,
         "url": reverse('invite_list'), "desc": "Invités enregistrés"},
        {"title": "Églises",                          "icon": "bi-bank2",               "count": nb_eglises,
         "url": reverse('eglise_list'), "desc": "Églises visibles pour votre profil"},
        {"title": "Églises de maison",                "icon": "bi-house-heart-fill",    "count": compter_de_eglise(EgliseMaison, request),
         "url": reverse('eglise_maison_list'), "desc": "Églises de maison rattachées"},
        {"title": "Ministères au sein de l'église",   "icon": "bi-diagram-2-fill",      "count": nb_ministeres,
         "url": reverse('ministere_au_sein_eglise_list'), "desc": "Ministères de l'église"},
    ]
    if acces_central:
        cartes_repertoires.insert(2, {
            "title": "Pasteurs", "icon": "bi-person-badge-fill", "count": nb_pasteurs,
            "url": reverse('pasteur_list'), "desc": "Pasteurs enregistrés",
        })

    # ----- Évènements -----
    cartes_evenements = []
    if acces_central:
        cartes_evenements = [
            {"title": "Naissances",      "icon": "bi-balloon-heart-fill", "count": donnees_de_eglise(Naissance.objects.all(), request).count(),
             "url": reverse('naissance_list'), "desc": "Naissances enregistrées"},
            {"title": "Affectations",    "icon": "bi-arrow-left-right",   "count": nb_affectations,
             "url": reverse('affectation_list'), "desc": "Affectations de pasteurs"},
            {"title": "Chrono pastoral", "icon": "bi-clock-history",      "count": nb_chronos,
             "url": reverse('chrono_pastoral_list'), "desc": "Parcours pastoraux"},
        ]

    # ----- Derniers invités enregistrés -----
    derniers_invites = donnees_de_eglise(Invite.objects.all(), request).order_by('-date_creation')[:5]

    context = {
        "menus": menus,
        "eglises": eglises,
        "nb_eglises": nb_eglises,
        "nb_invites": nb_invites,
        "nb_membres": nb_membres,
        "nb_pasteurs": nb_pasteurs,
        "stats": stats,
        "hommes": hommes,
        "femmes": femmes,
        "diagramme_sexe_svg": generer_diagramme_circulaire_sexe_svg(hommes, femmes),
        "cartes_repertoires": cartes_repertoires,
        "cartes_evenements": cartes_evenements,
        "perimetre_global": acces_central,
        "derniers_invites": derniers_invites,
        "user": request.user,
    }
    return render(request, "accueil.html", context)

def attente_activation(request):
    """Page d'attente après inscription en attente d'activation par administrateur"""
    return render(request, 'attente_activation.html')


@login_required(login_url='connexion')
def dashboard_graphique_sexe(request):
    """Sert le diagramme circulaire Hommes/Femmes du tableau de bord sous
    forme d'image PNG générée à la volée avec matplotlib (téléchargeable /
    imprimable indépendamment de la page)."""
    from django.http import HttpResponse
    membres = donnees_de_eglise(Membre.objects.all(), request)
    hommes = membres.filter(sexe='Masculin').count()
    femmes = membres.filter(sexe='Féminin').count()
    image_bytes = generer_diagramme_circulaire_sexe(hommes, femmes)
    return HttpResponse(image_bytes, content_type='image/png')


def deconnexion(request):
    # inactivite.js redirige ici avec ?motif=inactivite après 15 min sans activité.
    # Le message est ajouté APRÈS logout() car logout() vide la session.
    par_inactivite = request.GET.get('motif') == 'inactivite'
    logout(request)
    if par_inactivite:
        minutes = settings.SESSION_COOKIE_AGE // 60
        messages.info(
            request,
            f"Vous avez été déconnecté après {minutes} minutes d'inactivité. "
            "Veuillez vous reconnecter.",
        )
    return redirect('connexion')


@never_cache
def session_ping(request):
    """« Battement de cœur » appelé par inactivite.js tant que l'utilisateur agit.

    La vue ne fait rien : c'est le simple passage d'une requête qui repousse
    l'expiration de la session (SESSION_SAVE_EVERY_REQUEST). Elle répond 401 (et non
    une redirection HTML) si la session a déjà expiré, pour que le script le détecte.
    """
    if not request.user.is_authenticated:
        return JsonResponse({'connecte': False}, status=401)
    return JsonResponse({'connecte': True})

@login_required(login_url='connexion')
def menu_view(request):
    # Menus filtrés selon le PROFIL (droit « Lire » par sous-menu) : même logique que le
    # context processor.
    from .context_processors import menus_context
    return render(request, 'base.html', {
        'menus': menus_context(request)['menus'],
        'user': request.user
    })

@login_required(login_url='connexion')
def eglise_list(request):
    eglises = donnees_de_eglise(
        Eglise.objects.select_related(
            'pasteur_actuel', 'pasteur_second', 'NomZone',
            'NomRegion__nom_station__nomchampsmission__typedechamp',
        ),
        request,
        champ='pk',
    ).order_by('-pk')
    return render(request, 'eglise_list.html', {'eglises': paginer(request, eglises)})

@login_required(login_url='connexion')
def eglise_detail(request, pk):
    eglise = get_object_or_404(donnees_de_eglise(Eglise.objects.all(), request, champ='pk'), pk=pk)
    form = EgliseForm(instance=eglise)
    return render(request, 'eglise_form.html', {
        'form': form, 'title': 'Église : consultation',
        'eglise': eglise, 'readonly': True, 'edit_url': 'eglise_update', 'object_pk': eglise.pk,
    })


@login_required(login_url='connexion')
@acces_centrale_ou_superuser(
    "Vous n'êtes pas autorisé à accéder aux données des églises."
)
def eglise_create(request):
    if request.method == 'POST':
        form = EgliseForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                eglise = form.save(commit=False)
                eglise.save()
                nb_affectations = _creer_affectations_depuis_eglise(eglise)
            messages.success(request, 'Église créée avec succès.')
            if nb_affectations:
                messages.info(
                    request,
                    f"{nb_affectations} affectation(s) créée(s) automatiquement pour le(s) pasteur(s) "
                    "sélectionné(s) : renseignez les dates de début/fin depuis le menu Affectations."
                )
            return redirect('eglise_list')
    else:
        form = EgliseForm()
    return render(request, 'eglise_form.html', {'form': form, 'title': 'Nouvelle église'})


def _creer_affectations_depuis_eglise(eglise):
    """Alimente la table Affectation à partir des pasteurs choisis à la création
    d'une église (pasteur actuel => « Pasteur principal », pasteur second =>
    « Pasteur auxiliaire »).

    Les dates de début et de fin sont laissées VIDES : elles seront complétées
    ensuite depuis l'écran de modification de l'affectation. Aucun doublon n'est
    créé si le pasteur a déjà une affectation ouverte (sans date de fin) dans
    cette église. Retourne le nombre d'affectations créées.
    """
    candidats = [
        (eglise.pasteur_actuel, 'Pasteur principal'),
        (eglise.pasteur_second, 'Pasteur auxiliaire'),
    ]
    deja_traites = set()
    crees = 0
    for pasteur, fonction in candidats:
        if pasteur is None or pasteur.pk in deja_traites:
            continue
        deja_traites.add(pasteur.pk)
        if Affectation.objects.filter(
            pasteur=pasteur, eglise=eglise, anneefin__isnull=True
        ).exists():
            continue
        Affectation.objects.create(
            pasteur=pasteur,
            eglise=eglise,
            fonction=fonction,
            ChampsMission=eglise.champ_liee,
            anneedebut=None,
            anneefin=None,
        )
        crees += 1
    return crees


@login_required(login_url='connexion')
def ajax_zones_par_region(request):
    """Renvoie en JSON les zones appartenant à la région demandée
    (utilisé pour filtrer la liste « Zone » dès qu'une région est choisie)."""
    region_id = request.GET.get('region') or ''
    if not region_id.isdigit():
        return JsonResponse({'zones': []})
    zones = ZoneChampsMission.objects.filter(nom_region_id=int(region_id)).order_by('nom_zone')
    return JsonResponse({
        'zones': [{'id': z.pk, 'nom': z.nom_zone} for z in zones],
    })


@login_required(login_url='connexion')
def eglise_update(request, pk):
    eglise = get_object_or_404(donnees_de_eglise(Eglise.objects.all(), request, champ='pk'), pk=pk)
    if request.method == 'POST':
        form = EgliseForm(request.POST, instance=eglise)
        if form.is_valid():
            form.save()
            messages.success(request, 'Église mise à jour avec succès.')
            return redirect('eglise_list')
    else:
        form = EgliseForm(instance=eglise)
    return render(request, 'eglise_form.html', {'form': form, 'title': 'Modifier église', 'eglise': eglise})


@login_required(login_url='connexion')
def eglise_delete(request, pk):
    eglise = get_object_or_404(donnees_de_eglise(Eglise.objects.all(), request, champ='pk'), pk=pk)
    if request.method == 'POST':
        eglise.delete()
        messages.success(request, 'Église supprimée avec succès.')
        return redirect('eglise_list')
    return render(request, 'eglise_confirm_delete.html', {'eglise': eglise})


#************************ Champs de mission ********************************
def _champs_mission_filtres(request):
    """Champs de mission filtrés comme à l'écran de liste (partagé avec l'état imprimable)."""
    search = request.GET.get('search', '').strip()
    champs = ChampsMission.objects.prefetch_related(
        'pasteurs',
        'stationchampsmission_set__regionchampsmission_set__zonechampsmission_set',
    ).order_by('-pk')
    if search:
        champs = champs.filter(
            Q(nomduchamp__icontains=search) |
            Q(typedechamp__lib_type_champ__icontains=search) |
            Q(ResponsableChamp__icontains=search) |
            Q(stationchampsmission__nom_station__icontains=search) |
            Q(stationchampsmission__regionchampsmission__nom_region__icontains=search) |
            Q(pasteurs__nom_complet__icontains=search)
        ).distinct()
    return champs, search


@login_required(login_url='connexion')
def champs_mission_list(request):
    champs, search = _champs_mission_filtres(request)
    return render(request, 'champs_mission_list.html', {
        'champs': paginer(request, champs), 'search': search,
    })


@login_required(login_url='connexion')
def champs_mission_detail(request, pk):
    champ = get_object_or_404(ChampsMission, pk=pk)
    form = ChampsMissionForm(instance=champ)
    contexte = {
        'form': form, 'title': 'Champ de mission : consultation',
        'champ': champ, 'readonly': True, 'edit_url': 'champs_mission_update', 'object_pk': champ.pk,
        'stations': champ.stationchampsmission_set.prefetch_related(
            'regionchampsmission_set__zonechampsmission_set'
        ).order_by('nom_station'),
        'stations': champ.stationchampsmission_set.order_by('nom_station'),
    }
    return render(request, 'champs_mission_form.html', contexte)


@login_required(login_url='connexion')
def champs_mission_create(request):
    if request.method == 'POST':
        form = ChampsMissionForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                champ = form.save()
            messages.success(request, 'Champ de mission créé avec succès.')
            return redirect('champs_mission_list')
    else:
        form = ChampsMissionForm()
    contexte = {'form': form, 'title': 'Nouveau champ de mission'}
    return render(request, 'champs_mission_form.html', contexte)


@login_required(login_url='connexion')
def champs_mission_update(request, pk):
    champ = get_object_or_404(ChampsMission, pk=pk)
    if request.method == 'POST':
        form = ChampsMissionForm(request.POST, instance=champ)
        if form.is_valid():
            with transaction.atomic():
                form.save()
            messages.success(request, 'Champ de mission mis à jour avec succès.')
            return redirect('champs_mission_list')
    else:
        form = ChampsMissionForm(instance=champ)
    contexte = {
        'form': form, 'title': 'Modifier le champ de mission',
        'champ': champ, 'object_pk': champ.pk,
        'stations': champ.stationchampsmission_set.prefetch_related(
            'regionchampsmission_set__zonechampsmission_set'
        ).order_by('nom_station'),
        'stations': champ.stationchampsmission_set.order_by('nom_station'),
    }
    return render(request, 'champs_mission_form.html', contexte)


@login_required(login_url='connexion')
def champs_mission_delete(request, pk):
    champ = get_object_or_404(ChampsMission, pk=pk)
    if request.method == 'POST':
        champ.delete()
        messages.success(request, 'Champ de mission supprimé avec succès.')
        return redirect('champs_mission_list')
    return render(request, 'champs_mission_confirm_delete.html', {
        'champ': champ,
        'pasteurs': champ.pasteurs.order_by('nom_complet'),
        'stations': champ.stationchampsmission_set.order_by('nom_station'),
    })


@login_required(login_url='connexion')
def deces_list(request):
    dececes = donnees_de_eglise(Deces.objects.all(), request).order_by('-pk')
    return render(request, 'deces_list.html', {'deces': paginer(request, dececes)})


@login_required(login_url='connexion')
def deces_detail(request, pk):
    deces = objet_de_eglise(Deces, request, pk)
    form = DecesForm(instance=deces)
    return render(request, 'deces_form.html', {
        'form': form, 'title': 'Décès : consultation',
        'deces': deces, 'readonly': True, 'edit_url': 'deces_update', 'object_pk': deces.pk,
    })


@login_required(login_url='connexion')
def deces_create(request):
    if request.method == 'POST':
        form = DecesForm(request.POST)
        if form.is_valid():
            deces = form.save(commit=False)
            deces.eglise = eglise_connectee(request)
            tracer_auteur(request, deces, creation=True)
            deces.save()
            messages.success(request, 'Décès créé avec succès.')
            return redirect('deces_list')
    else:
        form = DecesForm()
    return render(request, 'deces_form.html', {'form': form, 'title': 'Nouveau décès'})


@login_required(login_url='connexion')
def deces_update(request, pk):
    deces = objet_de_eglise(Deces, request, pk)
    if request.method == 'POST':
        form = DecesForm(request.POST, instance=deces)
        if form.is_valid():
            deces = form.save(commit=False)
            tracer_auteur(request, deces, creation=False)
            deces.save()
            messages.success(request, 'Décès mis à jour avec succès.')
            return redirect('deces_list')
    else:
        form = DecesForm(instance=deces)
    return render(request, 'deces_form.html', {'form': form, 'title': 'Modifier décès'})


@login_required(login_url='connexion')
def deces_delete(request, pk):
    deces = objet_de_eglise(Deces, request, pk)
    if request.method == 'POST':
        deces.delete()
        messages.success(request, 'Décès supprimé avec succès.')
        return redirect('deces_list')
    return render(request, 'deces_confirm_delete.html', {'deces': deces})


@login_required(login_url='connexion')
def eglise_maison_list(request):
    eglises_maisons = donnees_de_eglise(EgliseMaison.objects.select_related('eglise'), request).order_by('-pk')
    return render(request, 'eglise_maison_list.html', {'eglises_maisons': paginer(request, eglises_maisons)})


@login_required(login_url='connexion')
def eglise_maison_detail(request, pk):
    eglise_maison = objet_de_eglise(EgliseMaison, request, pk)
    form = EgliseMaisonForm(instance=eglise_maison)
    return render(request, 'eglise_maison_form.html', {
        'form': form, 'title': 'Église de maison : consultation',
        'eglise_maison': eglise_maison, 'readonly': True,
        'edit_url': 'eglise_maison_update', 'object_pk': eglise_maison.pk,
    })


@login_required(login_url='connexion')
def eglise_maison_create(request):
    if request.method == 'POST':
        form = EgliseMaisonForm(request.POST)
        if form.is_valid():
            eglise_maison = form.save(commit=False)
            eglise_maison.eglise = eglise_connectee(request)
            eglise_maison.save()
            messages.success(request, 'Église maison créée avec succès.')
            return redirect('eglise_maison_list')
    else:
        form = EgliseMaisonForm()
    return render(request, 'eglise_maison_form.html', {'form': form, 'title': 'Nouvelle église maison'})


@login_required(login_url='connexion')
def eglise_maison_update(request, pk):
    eglise_maison = objet_de_eglise(EgliseMaison, request, pk)
    if request.method == 'POST':
        form = EgliseMaisonForm(request.POST, instance=eglise_maison)
        if form.is_valid():
            form.save()
            messages.success(request, 'Église maison mise à jour avec succès.')
            return redirect('eglise_maison_list')
    else:
        form = EgliseMaisonForm(instance=eglise_maison)
    return render(request, 'eglise_maison_form.html', {'form': form, 'title': 'Modifier église maison'})


@login_required(login_url='connexion')
def eglise_maison_delete(request, pk):
    eglise_maison = objet_de_eglise(EgliseMaison, request, pk)
    if request.method == 'POST':
        eglise_maison.delete()
        messages.success(request, 'Église maison supprimée avec succès.')
        return redirect('eglise_maison_list')
    return render(request, 'eglise_maison_confirm_delete.html', {'eglise_maison': eglise_maison})

#---mes fonction affectation-----
@login_required(login_url='connexion')
def affectation_detail(request, pk):
    affectation = objet_de_eglise(Affectation, request, pk)
    form = AffectationForm(instance=affectation, choisir_eglise=request.user.is_superuser)
    return render(request, 'affectation_form.html', {
        'form': form, 'title': 'Affectation : consultation',
        'affectation': affectation, 'readonly': True,
        'edit_url': 'affectation_update', 'object_pk': affectation.pk,
    })


@login_required(login_url='connexion')
def affectation_create(request):
    if request.method == 'POST':
        form = AffectationForm(request.POST, choisir_eglise=request.user.is_superuser)
        if form.is_valid():
            affectation = form.save(commit=False)
            if not request.user.is_superuser:
                # admin_eglise / utilisateur : église imposée par le profil
                affectation.eglise = eglise_de_saisie(request)
            # superutilisateur : l'église vient du sélecteur du formulaire
            affectation.save()
            messages.success(request, 'Affectation créée avec succès.')
            return redirect('affectation_list')
    else:
        form = AffectationForm(choisir_eglise=request.user.is_superuser)
    return render(request, 'affectation_form.html', {'form': form, 'title': 'Nouvelle affectation'})

@login_required(login_url='connexion')
def chronologie_historique_create(request):
    """Bouton « Ajouter historique Chrono » (liste des affectations) : saisie libre du nom, du prénom,
    de la date de début et de la date de fin. La ligne est enregistrée dans AFFECTATION SANS pasteur
    (pas de ForeignKey) et alimente la chronologie pastorale de l'église. L'église vient du profil
    connecté ; le superutilisateur la choisit."""
    choisir = request.user.is_superuser
    if request.method == 'POST':
        form = ChronologieHistoriqueForm(request.POST, choisir_eglise=choisir)
        if form.is_valid():
            affectation = form.save(commit=False)
            affectation.pasteur = None
            affectation.fonction = form.cleaned_data['fonction']
            if not choisir:
                affectation.eglise = eglise_de_saisie(request)
                if affectation.eglise is None:
                    messages.error(request, "Aucune église n'est associée à votre compte.")
                    return redirect('affectation_list')
            else:
                affectation.eglise = form.cleaned_data['eglise']
            if affectation.anneedebut:
                affectation.duree = anciennete_texte_chrono(affectation.anneedebut, affectation.anneefin or date.today())
            affectation.save()
            messages.success(request, "Historique chrono ajouté avec succès.")
            return redirect('affectation_list')
    else:
        form = ChronologieHistoriqueForm(choisir_eglise=choisir)
    return render(request, 'chronologie_historique_form.html', {'form': form, 'title': 'Ajouter historique Chrono'})


@login_required(login_url='connexion')
def affectation_update(request, pk):
    affectation = objet_de_eglise(Affectation, request, pk)

    # Blocage immédiat si la date de fin est déjà renseignée en base
    if affectation.anneefin:
        messages.warning(
            request,
            "Cette affectation est clôturée (date de fin déjà renseignée) "
            "et ne peut plus être modifiée."
        )
        return redirect('affectation_list')

    if request.method == 'POST':
        form = AffectationForm(request.POST, instance=affectation, choisir_eglise=request.user.is_superuser)
        if form.is_valid():
            form.save()
            messages.success(request, 'Affectation mise à jour avec succès.')
            return redirect('affectation_list')
    else:
        form = AffectationForm(instance=affectation)

    return render(request, 'affectation_form.html', {'form': form, 'title': 'Modifier affectation', 'object_pk': pk})


@login_required(login_url='connexion')
def ajax_pasteur_affecte(request):
    """Renvoie en JSON le pasteur actuellement affecté (table Affectation,
    "actuellement" = anneefin non renseignée) à l'église et/ou au champ de
    mission demandés. Utilisé par le formulaire Affectation pour afficher,
    en lecture seule, qui est déjà en poste — sans présélectionner ni
    bloquer le champ "pasteur" du formulaire.
    """
    eglise_id = request.GET.get('eglise') or ''
    champ_id = request.GET.get('champ_mission') or ''
    exclure_pk = request.GET.get('exclure') or ''

    # Hors superutilisateur, l'église est celle du compte connecté (le
    # formulaire n'affiche pas de sélecteur d'église dans ce cas).
    if not eglise_id and not request.user.is_superuser:
        eglise_compte = eglise_de_saisie(request)
        if eglise_compte:
            eglise_id = str(eglise_compte.pk)

    if not eglise_id and not champ_id:
        return JsonResponse({'trouve': False})

    affectations = donnees_de_eglise(
        Affectation.objects.filter(anneefin__isnull=True).exclude(pasteur__isnull=True),
        request,
    )
    if eglise_id:
        affectations = affectations.filter(eglise_id=eglise_id)
    if champ_id:
        affectations = affectations.filter(ChampsMission_id=champ_id)
    if exclure_pk:
        affectations = affectations.exclude(pk=exclure_pk)

    affectation = affectations.select_related('pasteur').order_by('-anneedebut').first()
    if not affectation or not affectation.pasteur:
        return JsonResponse({'trouve': False})

    pasteur = affectation.pasteur
    return JsonResponse({
        'trouve': True,
        'nom_complet': pasteur.nom_complet,
        'telephone': pasteur.cel1 or '',
        'fonction': affectation.fonction,
        'ministere': affectation.get_ministere_display() if affectation.ministere else '',
        'anneedebut': affectation.anneedebut.strftime('%d/%m/%Y') if affectation.anneedebut else '',
    })


@login_required(login_url='connexion')
def affectation_delete(request, pk):
    affectation = objet_de_eglise(Affectation, request, pk)
    # Blocage immédiat si la date de fin est déjà renseignée en base
    if affectation.anneefin:
        messages.warning(
            request,
            "Cette affectation est clôturée (date de fin déjà renseignée) "
            "et ne peut plus être supprimée."
        )
        return redirect('affectation_list')
    
    
    if request.method == 'POST':
        affectation.delete()
        messages.success(request, 'Affectation supprimée avec succès.')
        return redirect('affectation_list')
    return render(request, 'affectation_confirm_delete.html', {'affectation': affectation})

#Formulaire de filtre pour Affectation
from datetime import datetime

def parse_date_fr(valeur):
    """Convertit 'JJ/MM/AAAA' en objet date. Retourne None si invalide."""
    try:
        return datetime.strptime(valeur.strip(), "%d/%m/%Y").date()
    except (ValueError, AttributeError):
        return None

#-----------Formulaire de filtre pour Affectation
@login_required(login_url='connexion')
def affectation_list(request):
    affectations = donnees_de_eglise(Affectation.objects.select_related('pasteur', 'eglise'), request)

    pasteur = request.GET.get('pasteur')
    eglise = request.GET.get('eglise')
    debut_mission = request.GET.get('debut_mission')
    fin_mission = request.GET.get('fin_mission')

    if pasteur:
        # Traverser la FK → chercher dans le champ nom du modèle Pasteur
        affectations = affectations.filter(
            Q(pasteur__nom_complet__icontains=pasteur)
            | Q(nom_libre__icontains=pasteur) | Q(prenom_libre__icontains=pasteur)
        )
    if eglise:
        # Traverser la FK → chercher dans le champ nom du modèle Eglise
        affectations = affectations.filter(eglise__nom_eglise__icontains=eglise)  # ✅
    
    
    if debut_mission:
        date_debut = parse_date_fr(debut_mission)
        if date_debut:
            affectations = affectations.filter(anneedebut__gte=date_debut)

    if fin_mission:
        date_fin = parse_date_fr(fin_mission)
        if date_fin:
            affectations = affectations.filter(anneefin__lte=date_fin)

    context = {
        'affectations': paginer(request, affectations.order_by('-pk')),
        'pasteur': pasteur,
        'eglise': eglise,
        'debut_mission': debut_mission,
        'fin_mission': fin_mission,
    }
    return render(request, 'affectation_list.html', context)
    
#*************

from AppInvite.utils import anciennete_texte as anciennete_texte_chrono  # noqa: E402


def _titre_pasteur(pasteur):
    """Titre affiché au-dessus du nom (APOTRE, PASTEUR…) ; « Pasteur » si non renseigné."""
    titre = (pasteur.titre or '').strip()
    return titre if titre and titre.lower() != 'non défini' else 'Pasteur'


def _eglises_chrono(request):
    """Églises dont le compte connecté peut consulter la chronologie pastorale."""
    return donnees_de_eglise(Eglise.objects.all(), request, champ='pk').order_by('nom_eglise')


def peut_imprimer_chronologie(user):
    """Impression des chronologies pastorales : superutilisateur (admin Django),
    profil « Utilisateur » (administration Django) et profil « Admin église »."""
    if not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    profil = getattr(user, 'profil', None)
    return bool(profil and profil.role in (Profil.ROLE_ADMIN_EGLISE, Profil.ROLE_UTILISATEUR))


def chronologie_impression_requise(view_func):
    """Réserve une vue d'état aux admins d'église et à l'admin Django."""
    @wraps(view_func)
    def wrapped_view(request, *args, **kwargs):
        if not peut_imprimer_chronologie(request.user):
            messages.error(request, "L'impression des chronologies pastorales est réservée "
                                    "à l'Admin église et à l'administrateur Django.")
            return redirect('chrono_pastoral_list')
        return view_func(request, *args, **kwargs)
    return wrapped_view


def _periode_exercice(debut, fin):
    """Période d'exercice lisible d'après les dates d'affectation.
    Fin vide = pasteur en poste : la durée court jusqu'à aujourd'hui."""
    if not debut:
        return {'duree': '', 'en_poste': not fin}
    return {'duree': anciennete_texte_chrono(debut, fin or date.today()), 'en_poste': not fin}


def _lignes_chronologie_eglise(eglise):
    """Liste des pasteurs d'une église, du plus ancien au plus récent, d'après les AFFECTATIONS
    (source unique : plus de double saisie). Départ vide = pasteur actuellement en poste."""
    affectations = (Affectation.objects.filter(eglise=eglise)
                    .filter(Q(pasteur__isnull=False) | ~Q(nom_libre=''))
                    .select_related('pasteur')
                    .order_by(F('anneedebut').asc(nulls_last=True), 'idaffectation'))
    return [{
        'affectation': a, 'pasteur': a.pasteur,
        'titre': _titre_pasteur(a.pasteur) if a.pasteur else 'Pasteur',
        'nom': a.pasteur.nom_complet if a.pasteur else a.nom_libre_complet,
        'fonction': a.fonction,
        'arrivee': a.anneedebut, 'depart': a.anneefin,
        **_periode_exercice(a.anneedebut, a.anneefin),
    } for a in affectations]


def _lignes_etat_eglise(eglise):
    """Lignes de l'état imprimable d'une église (textes en majuscules)."""
    return [{'titre': l['titre'].upper(), 'nom': l['nom'].upper(), 'fonction': (l['fonction'] or '').upper(),
             'arrivee': l['arrivee'], 'depart': l['depart'], 'duree': l['duree'], 'en_poste': l['en_poste']}
            for l in _lignes_chronologie_eglise(eglise)]


@login_required(login_url='connexion')
def chrono_pastoral_list(request):
    """Chronologie pastorale d'une église (liste de ses pasteurs avec dates d'arrivée et de départ)."""
    eglises = _eglises_chrono(request)
    eglise = None
    choix = request.GET.get('eglise', '').strip()
    if choix.isdigit():
        eglise = eglises.filter(pk=int(choix)).first()
    if eglise is None:
        eglise = eglise_connectee(request) if eglise_connectee(request) in list(eglises) else eglises.first()
    return render(request, 'chronologie_pastorale.html', {
        'eglise': eglise, 'eglises': eglises,
        'lignes': _lignes_chronologie_eglise(eglise) if eglise else [],
        'peut_imprimer': peut_imprimer_chronologie(request.user),
    })


@login_required(login_url='connexion')
@chronologie_impression_requise
def chronologie_pastorale_etat(request, pk):
    """État imprimable « CHRONOLOGIE PASTORALE » d'une église (modèle du tableau reçu)."""
    eglise = get_object_or_404(_eglises_chrono(request), pk=pk)
    return render(request, 'chronologie_pastorale_print.html', {
        'blocs': [{'eglise': eglise, 'lignes': _lignes_etat_eglise(eglise)}], 'mode': 'eglise',
        'retour': reverse('chrono_pastoral_list') + f'?eglise={eglise.pk}',
    })


@login_required(login_url='connexion')
@chronologie_impression_requise
def chronologies_pastorales_etat(request):
    """État imprimable des chronologies pastorales de plusieurs églises, une église par page :
    l'admin Django choisit une église ou « toutes » ; l'Admin église n'obtient que la sienne."""
    eglises = _eglises_chrono(request)
    choix = request.GET.get('eglise', '').strip()
    if choix.isdigit():
        eglises = eglises.filter(pk=int(choix))
    blocs = [{'eglise': e, 'lignes': _lignes_etat_eglise(e)} for e in eglises]
    return render(request, 'chronologie_pastorale_print.html', {
        'blocs': blocs, 'mode': 'eglise', 'retour': reverse('chrono_pastoral_list'),
    })


@login_required(login_url='connexion')
@chronologie_impression_requise
@pasteur_introuvable_redirige
def pasteur_parcours_etat(request, pk):
    """Parcours d'un pasteur : les églises où il a servi, avec dates d'arrivée, de départ et durée."""
    pasteur = objet_de_eglise(Pasteur, request, pk)
    affectations = (Affectation.objects.filter(pasteur=pasteur).select_related('eglise')
                    .order_by(F('anneedebut').asc(nulls_last=True), 'idaffectation'))
    lignes = [{'titre': (a.fonction or '').upper(),
               'nom': (a.eglise.nom_eglise if a.eglise else 'Église inconnue').upper(),
               'fonction': '', 'arrivee': a.anneedebut, 'depart': a.anneefin,
               **_periode_exercice(a.anneedebut, a.anneefin)} for a in affectations]
    return render(request, 'chronologie_pastorale_print.html', {
        'pasteur': pasteur, 'blocs': [{'lignes': lignes}], 'mode': 'pasteur',
        'titre_pasteur': f"{_titre_pasteur(pasteur)} {pasteur.nom_complet}".upper(),
        'retour': reverse('pasteur_detail', args=[pasteur.pk]),
    })


@login_required(login_url='connexion')
def chrono_pastoral_detail(request, pk):
    chrono = objet_de_eglise(ChronoPastoral, request, pk)
    form = ChronoPastoralForm(instance=chrono)
    return render(request, 'chrono_pastoral_form.html', {
        'form': form, 'title': 'Chrono pastoral : consultation',
        'chrono': chrono, 'readonly': True,
        'edit_url': 'chrono_pastoral_update', 'object_pk': chrono.pk,
    })


@login_required(login_url='connexion')
def chrono_pastoral_create(request):
    if request.method == 'POST':
        form = ChronoPastoralForm(request.POST)
        if form.is_valid():
            chrono = form.save(commit=False)
            chrono.eglise = eglise_connectee(request)
            chrono.save()
            messages.success(request, 'Chrono pastoral créé avec succès.')
            return redirect('chrono_pastoral_list')
    else:
        form = ChronoPastoralForm()
    return render(request, 'chrono_pastoral_form.html', {'form': form, 'title': 'Nouveau chrono pastoral'})


@login_required(login_url='connexion')
def chrono_pastoral_update(request, pk):
    chrono = objet_de_eglise(ChronoPastoral, request, pk)
    if request.method == 'POST':
        form = ChronoPastoralForm(request.POST, instance=chrono)
        if form.is_valid():
            form.save()
            messages.success(request, 'Chrono pastoral mis à jour avec succès.')
            return redirect('chrono_pastoral_list')
    else:
        form = ChronoPastoralForm(instance=chrono)
    return render(request, 'chrono_pastoral_form.html', {'form': form, 'title': 'Modifier chrono pastoral'})


@login_required(login_url='connexion')
def chrono_pastoral_delete(request, pk):
    chrono = objet_de_eglise(ChronoPastoral, request, pk)
    if request.method == 'POST':
        chrono.delete()
        messages.success(request, 'Chrono pastoral supprimé avec succès.')
        return redirect('chrono_pastoral_list')
    return render(request, 'chrono_pastoral_confirm_delete.html', {'chrono': chrono})


@login_required(login_url='connexion')
def parcours_missionnaire_list(request):
    parcours = _parcours_missionnaires_accessibles(request).select_related('pasteur').order_by('-idparc')
    return render(request, 'parcours_missionnaire_list.html', {'parcours': paginer(request, parcours)})


@login_required(login_url='connexion')
def parcours_missionnaire_detail(request, pk):
    parcours = _parcours_a_gerer_ou_404(request, pk)
    form = _preparer_pasteur_parcours(ParcoursMissionnaireForm(instance=parcours), request)
    return render(request, 'parcours_missionnaire_form.html', {
        'form': form, 'title': 'Parcours missionnaire : consultation',
        'parcours': parcours, 'readonly': True,
    })


@login_required(login_url='connexion')
def parcours_missionnaire_create(request):
    if request.method == 'POST':
        form = _preparer_pasteur_parcours(ParcoursMissionnaireForm(request.POST), request)
        if form.is_valid():
            parcours = form.save(commit=False)
            parcours.eglise = eglise_connectee(request)
            parcours.save()
            messages.success(request, 'Parcours missionnaire créé avec succès.')
            return redirect('parcours_missionnaire_list')
    else:
        form = _preparer_pasteur_parcours(ParcoursMissionnaireForm(), request)
    return render(request, 'parcours_missionnaire_form.html', {'form': form, 'title': 'Nouveau parcours missionnaire'})


@login_required(login_url='connexion')
def parcours_missionnaire_update(request, pk):
    parcours = _parcours_a_gerer_ou_404(request, pk)
    if request.method == 'POST':
        form = _preparer_pasteur_parcours(
            ParcoursMissionnaireForm(request.POST, instance=parcours), request)
        if form.is_valid():
            form.save()
            messages.success(request, 'Parcours missionnaire mis à jour avec succès.')
            return redirect('parcours_missionnaire_list')
    else:
        form = _preparer_pasteur_parcours(ParcoursMissionnaireForm(instance=parcours), request)
    return render(request, 'parcours_missionnaire_form.html', {'form': form, 'title': 'Modifier parcours missionnaire'})


@login_required(login_url='connexion')
def parcours_missionnaire_delete(request, pk):
    parcours = _parcours_a_gerer_ou_404(request, pk)
    if request.method == 'POST':
        parcours.delete()
        messages.success(request, 'Parcours missionnaire supprimé avec succès.')
        return redirect('parcours_missionnaire_list')
    return render(request, 'parcours_missionnaire_confirm_delete.html', {'parcours': parcours})


def _admin_central_parcours(request):
    profil = getattr(request.user, 'profil', None)
    eglise = eglise_connectee(request)
    return bool(
        request.user.is_superuser
        or (
            profil and profil.role == Profil.ROLE_ADMIN_EGLISE
            and eglise and eglise.typeEglise == 'Eglise centrale'
        )
    )


def _parcours_missionnaires_accessibles(request):
    qs = ParcoursMissionnaire.objects.all()
    if _admin_central_parcours(request):
        return qs
    return donnees_de_eglise(qs, request)


def _preparer_pasteur_parcours(form, request):
    pasteurs = Pasteur.objects.all() if _admin_central_parcours(request) else donnees_de_eglise(
        Pasteur.objects.all(), request)
    form.fields['pasteur'].queryset = pasteurs.order_by('nom_pst', 'prenoms_pst')
    return form


def _parcours_a_gerer_ou_404(request, pk):
    """Un admin local est limité à son église; l'église centrale garde sa vue d'ensemble."""
    return get_object_or_404(_parcours_missionnaires_accessibles(request), pk=pk)


@login_required(login_url='connexion')
def enfant_adoptif_list(request):
    search = request.GET.get('search', '').strip()
    sexe = request.GET.get('sexe', '').strip()
    profession = request.GET.get('profession', '').strip()

    enfants = donnees_de_eglise(EnfantAdoptif.objects.select_related('pasteur'), request)

    if search:
        enfants = enfants.filter(
            Q(nom_prenoms__icontains=search)
        )
    if sexe:
        enfants = enfants.filter(sexe__icontains=sexe)
    if profession:
        enfants = enfants.filter(profession__icontains=profession)

    enfants = enfants.order_by('-pk')

    return render(request, 'enfant_adoptif_list.html', {
        'enfants': paginer(request, enfants),
        'search': search,
        'sexe': sexe,
        'profession': profession,
    })


@login_required(login_url='connexion')
def enfant_adoptif_detail(request, pk):
    enfant = objet_de_eglise(EnfantAdoptif, request, pk)
    form = EnfantAdoptifForm(instance=enfant)
    _preparer_pasteur_pere(form, request, 'pasteur')
    return render(request, 'enfant_adoptif_form.html', {
        'form': form, 'title': 'Enfant adoptif : consultation',
        'enfant': enfant, 'readonly': True,
        'edit_url': 'enfant_adoptif_update', 'object_pk': enfant.pk,
    })


@login_required(login_url='connexion')
def enfant_adoptif_create(request):
    if request.method == 'POST':
        form = EnfantAdoptifForm(request.POST)
        _preparer_pasteur_pere_verrouille(form, request, 'pasteur')
        if form.is_valid():
            enfant = form.save(commit=False)
            enfant.eglise = eglise_connectee(request)
            enfant.save()
            messages.success(request, 'Enfant adoptif créé avec succès.')
            return _retour(request, 'enfant_adoptif_list')
    else:
        form = EnfantAdoptifForm(initial=_pasteur_initial(request, 'pasteur'))
    _preparer_pasteur_pere_verrouille(form, request, 'pasteur')
    return render(request, 'enfant_adoptif_form.html', {'form': form, 'title': 'Nouvel enfant adoptif'})


@login_required(login_url='connexion')
def enfant_adoptif_update(request, pk):
    enfant = objet_de_eglise(EnfantAdoptif, request, pk)
    if request.method == 'POST':
        form = EnfantAdoptifForm(request.POST, instance=enfant)
        _preparer_pasteur_pere(form, request, 'pasteur')
        if form.is_valid():
            form.save()
            messages.success(request, 'Enfant adoptif mis à jour avec succès.')
            return _retour(request, 'enfant_adoptif_list')
    else:
        form = EnfantAdoptifForm(instance=enfant)
    _preparer_pasteur_pere(form, request, 'pasteur')
    return render(request, 'enfant_adoptif_form.html', {'form': form, 'title': 'Modifier enfant adoptif'})


@login_required(login_url='connexion')
def enfant_adoptif_delete(request, pk):
    enfant = objet_de_eglise(EnfantAdoptif, request, pk)
    if request.method == 'POST':
        enfant.delete()
        messages.success(request, 'Enfant adoptif supprimé avec succès.')
        return _retour(request, 'enfant_adoptif_list')
    return render(request, 'enfant_adoptif_confirm_delete.html', {'enfant': enfant})


@login_required(login_url='connexion')
def ministere_departement_list(request):
    search = request.GET.get('search', '').strip()
    ministere_abrege = request.GET.get('ministere_abrege', '').strip()

    ministeres = donnees_de_eglise(MinistereDepartement.objects.select_related('pasteur'), request)

    if search:
        ministeres = ministeres.filter(
            Q(designation_long__icontains=search) |
            Q(ministere_abrege__icontains=search)
        )
    if ministere_abrege:
        ministeres = ministeres.filter(ministere_abrege__icontains=ministere_abrege)

    ministeres = ministeres.order_by('-pk')

    return render(request, 'ministere_departement_list.html', {
        'ministeres': paginer(request, ministeres),
        'search': search,
        'ministere_abrege': ministere_abrege,
    })


@login_required(login_url='connexion')
def ministere_departement_detail(request, pk):
    ministere = objet_de_eglise(MinistereDepartement, request, pk)
    form = MinistereDepartementForm(instance=ministere)
    return render(request, 'ministere_departement_form.html', {
        'form': form, 'title': 'Ministère / Département : consultation',
        'ministere': ministere, 'readonly': True,
        'edit_url': 'ministere_departement_update', 'object_pk': ministere.pk,
    })


@login_required(login_url='connexion')
def ministere_departement_create(request):
    if request.method == 'POST':
        form = MinistereDepartementForm(request.POST)
        if form.is_valid():
            ministere = form.save(commit=False)
            ministere.eglise = eglise_de_saisie(request)
            ministere.save()
            messages.success(request, 'Ministère département créé avec succès.')
            return redirect('ministere_departement_list')
    else:
        form = MinistereDepartementForm()
    return render(request, 'ministere_departement_form.html', {'form': form, 'title': 'Nouveau ministère département'})


@login_required(login_url='connexion')
def ministere_departement_update(request, pk):
    ministere = objet_de_eglise(MinistereDepartement, request, pk)
    if request.method == 'POST':
        form = MinistereDepartementForm(request.POST, instance=ministere)
        if form.is_valid():
            form.save()
            messages.success(request, 'Ministère département mis à jour avec succès.')
            return redirect('ministere_departement_list')
    else:
        form = MinistereDepartementForm(instance=ministere)
    return render(request, 'ministere_departement_form.html', {'form': form, 'title': 'Modifier ministère département'})


@login_required(login_url='connexion')
def ministere_departement_delete(request, pk):
    ministere = objet_de_eglise(MinistereDepartement, request, pk)
    if request.method == 'POST':
        ministere.delete()
        messages.success(request, 'Ministère département supprimé avec succès.')
        return redirect('ministere_departement_list')
    return render(request, 'ministere_departement_confirm_delete.html', {'ministere': ministere})


@login_required(login_url='connexion')
def ministere_au_sein_eglise_list(request):
    search = request.GET.get('search', '').strip()
    respo_region = request.GET.get('respo_region', '').strip()
    respo_zone = request.GET.get('respo_zone', '').strip()

    ministeres = donnees_de_eglise(MinistereAuSeinEglise.objects.select_related('eglise', 'ministere_departement', 'pasteur_tete'), request)

    if search:
        ministeres = ministeres.filter(
            Q(respo_region__icontains=search) |
            Q(respo_zone__icontains=search)
        )
    if respo_region:
        ministeres = ministeres.filter(respo_region__icontains=respo_region)
    if respo_zone:
        ministeres = ministeres.filter(respo_zone__icontains=respo_zone)

    ministeres = ministeres.order_by('-pk')

    return render(request, 'ministere_au_sein_eglise_list.html', {
        'ministeres': paginer(request, ministeres),
        'search': search,
        'respo_region': respo_region,
        'respo_zone': respo_zone,
    })


@login_required(login_url='connexion')
def ministere_au_sein_eglise_detail(request, pk):
    ministere = objet_de_eglise(MinistereAuSeinEglise, request, pk)
    form = _preparer_pasteur_tete(MinistereAuSeinEgliseForm(instance=ministere), request)
    return render(request, 'ministere_au_sein_eglise_form.html', {
        'form': form, 'title': "Ministère au sein de l'église : consultation",
        'ministere': ministere, 'readonly': True,
        'edit_url': 'ministere_au_sein_eglise_update', 'object_pk': ministere.pk,
        'pasteurs_ministeres': _pasteurs_des_ministeres(),
    })


@login_required(login_url='connexion')
def ministere_au_sein_eglise_create(request):
    if request.method == 'POST':
        form = _preparer_pasteur_tete(MinistereAuSeinEgliseForm(request.POST), request)
        if form.is_valid():
            ministere = form.save(commit=False)
            ministere.eglise = eglise_de_saisie(request)
            ministere.save()
            messages.success(request, 'Ministère au sein église créé avec succès.')
            return redirect('ministere_au_sein_eglise_list')
    else:
        form = _preparer_pasteur_tete(MinistereAuSeinEgliseForm(), request)
    return render(request, 'ministere_au_sein_eglise_form.html', {'form': form, 'title': 'Nouveau ministère au sein église', 'pasteurs_ministeres': _pasteurs_des_ministeres()})

@login_required(login_url='connexion')
def ministere_au_sein_eglise_update(request, pk):
    ministere = objet_de_eglise(MinistereAuSeinEglise, request, pk)
    if request.method == 'POST':
        form = _preparer_pasteur_tete(MinistereAuSeinEgliseForm(request.POST, instance=ministere), request)
        if form.is_valid():
            form.save()
            messages.success(request, 'Ministère au sein église mis à jour avec succès.')
            return redirect('ministere_au_sein_eglise_list')
    else:
        form = _preparer_pasteur_tete(MinistereAuSeinEgliseForm(instance=ministere), request)
    return render(request, 'ministere_au_sein_eglise_form.html', {'form': form, 'title': 'Modifier ministère au sein église', 'pasteurs_ministeres': _pasteurs_des_ministeres()})


@login_required(login_url='connexion')
def ministere_au_sein_eglise_delete(request, pk):
    ministere = objet_de_eglise(MinistereAuSeinEglise, request, pk)
    if request.method == 'POST':
        ministere.delete()
        messages.success(request, 'Ministère au sein église supprimé avec succès.')
        return redirect('ministere_au_sein_eglise_list')
    return render(request, 'ministere_au_sein_eglise_confirm_delete.html', {'ministere': ministere})


def _disciplines_filtrees(request):
    """Filtres COMMUNS à la liste des disciplines et à son état imprimable.
    (Avant : le champ « Recherche » de l'écran n'était branché sur rien.)"""
    f = {
        'search': request.GET.get('search', '').strip(),
        'date_debut': request.GET.get('date_debut', '').strip(),
        'date_fin': request.GET.get('date_fin', '').strip(),
    }
    disciplines = donnees_de_eglise(Discipline.objects.all(), request)
    for mot in f['search'].split():
        disciplines = disciplines.filter(
            Q(nom_prenoms__icontains=mot) | Q(motif__icontains=mot) |
            Q(type__icontains=mot) | Q(nature__icontains=mot) | Q(dept__icontains=mot)
        )
    debut = parse_date_fr(f['date_debut'])
    if debut:
        disciplines = disciplines.filter(date_disc__gte=debut)
    fin = parse_date_fr(f['date_fin'])
    if fin:
        disciplines = disciplines.filter(date_disc__lte=fin)
    return disciplines.order_by('-date_disc', '-pk'), f


@login_required(login_url='connexion')
def discipline_list(request):
    disciplines, f = _disciplines_filtrees(request)
    return render(request, 'discipline_list.html', {
        'disciplines': paginer(request, disciplines),
        'search': f['search'], 'date_debut': f['date_debut'], 'date_fin': f['date_fin'],
        'query_string': _query_sans_page(request),
    })


@login_required(login_url='connexion')
def discipline_detail(request, pk):
    discipline = objet_de_eglise(Discipline, request, pk)
    form = DisciplineForm(instance=discipline)
    return render(request, 'discipline_form.html', {
        'form': form, 'title': 'Discipline : consultation',
        'discipline': discipline, 'readonly': True,
        'edit_url': 'discipline_update', 'object_pk': discipline.pk,
    })


@login_required(login_url='connexion')
def discipline_create(request):
    if request.method == 'POST':
        form = DisciplineForm(request.POST)
        if form.is_valid():
            discipline = form.save(commit=False)
            discipline.eglise = eglise_connectee(request)
            tracer_auteur(request, discipline, creation=True)
            discipline.save()
            messages.success(request, 'Discipline créée avec succès.')
            return redirect('discipline_list')
    else:
        form = DisciplineForm()
    return render(request, 'discipline_form.html', {'form': form, 'title': 'Nouvelle discipline'})


@login_required(login_url='connexion')
def discipline_update(request, pk):
    discipline = objet_de_eglise(Discipline, request, pk)
    if request.method == 'POST':
        form = DisciplineForm(request.POST, instance=discipline)
        if form.is_valid():
            discipline = form.save(commit=False)
            tracer_auteur(request, discipline, creation=False)
            discipline.save()
            messages.success(request, 'Discipline mise à jour avec succès.')
            return redirect('discipline_list')
    else:
        form = DisciplineForm(instance=discipline)
    return render(request, 'discipline_form.html', {'form': form, 'title': 'Modifier discipline'})


@login_required(login_url='connexion')
def discipline_delete(request, pk):
    discipline = objet_de_eglise(Discipline, request, pk)
    if request.method == 'POST':
        discipline.delete()
        messages.success(request, 'Discipline supprimée avec succès.')
        return redirect('discipline_list')
    return render(request, 'discipline_confirm_delete.html', {'discipline': discipline})


def _invites_filtrees(request):
    """Filtres COMMUNS à la liste des invités et à son état imprimable.
    Retourne (queryset, valeurs des filtres pour réafficher les formulaires)."""
    f = {
        'search': request.GET.get('search', '').strip(),
        'telephone': request.GET.get('telephone', '').strip(),
        'date_programme': request.GET.get('date_programme', '').strip(),
        'date_debut': request.GET.get('date_debut', '').strip(),
        'date_fin': request.GET.get('date_fin', '').strip(),
    }
    toutes_eglises = voit_toutes_les_eglises(request)
    invites = invites_visibles(request)
    f['eglise'] = ''
    if toutes_eglises:
        invites = invites.select_related('eglise')
        eglise_id = request.GET.get('eglise', '').strip()
        if eglise_id.isdigit():
            f['eglise'] = eglise_id
            invites = invites.filter(eglise_id=int(eglise_id))
    if f['date_debut']:
        date_debut_parsed = parse_date_fr(f['date_debut'])
        if date_debut_parsed:
            invites = invites.filter(date_programme__gte=date_debut_parsed)
    if f['date_fin']:
        date_fin_parsed = parse_date_fr(f['date_fin'])
        if date_fin_parsed:
            invites = invites.filter(date_programme__lte=date_fin_parsed)
    if f['search']:
        invites = invites.filter(
            Q(nom_complet__icontains=f['search']) |
            Q(nom_inv__icontains=f['search']) |
            Q(prenoms_inv__icontains=f['search'])
        )
    if f['telephone']:
        invites = invites.filter(telephone_inv__icontains=f['telephone'])
    if f['date_programme']:
        invites = invites.filter(date_programme__icontains=f['date_programme'])
    if toutes_eglises:
        # Tri par église (A→Z), puis les plus récents d'abord dans chaque église.
        return invites.order_by('eglise__nom_eglise', '-pk'), f
    return invites.order_by('-pk'), f


@login_required(login_url='connexion')
def invite_list(request):
    invites, f = _invites_filtrees(request)

    # Pagination : 50 invités par page (?tout=1 : liste complète, utilisée par l'export Excel / l'impression)
    total, hommes, femmes = effectifs_par_sexe(invites)   # 1 seule requête (total + Homme/Femme)
    taille_page = max(min(total, LISTE_MAX_TOUT), 1) if request.GET.get('tout') else 50
    paginator = Paginator(invites, taille_page)
    paginator.__dict__['count'] = total
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    return render(request, 'invite_list.html', {
        'invites': page_obj,
        'page_obj': page_obj,
        'paginator': paginator,
        'total_invites': paginator.count,
        'hommes': hommes, 'femmes': femmes,
        'search': f['search'],
        'telephone': f['telephone'],
        'date_debut': f['date_debut'],
        'date_fin': f['date_fin'],
        'date_programme': f['date_programme'],
        'query_string': request.GET.urlencode(),
        'filtre_eglise_possible': voit_toutes_les_eglises(request),
        'eglises_filtre': Eglise.objects.order_by('nom_eglise').only('idfeglise', 'nom_eglise')
                          if voit_toutes_les_eglises(request) else [],
        'eglise_filtre': f['eglise'],
    })


@login_required(login_url='connexion')
def invite_liste_etat(request):
    """État imprimable de la LISTE des invités (template invite_liste_etat.html),
    avec les mêmes filtres que l'écran « Liste des invités »."""
    invites, f = _invites_filtrees(request)
    lignes = list(invites.only(
        'nom_complet', 'date_programme', 'natureprogramme', 'nom_programme', 'sexe',
        'age_inv', 'telephone_inv', 'commune_inv', 'quartier_inv', 'enregistre_par',
        'eglise__nom_eglise',
    ))
    total = len(lignes)
    hommes = sum(1 for i in lignes if i.sexe in ('M', 'Masculin'))
    femmes = sum(1 for i in lignes if i.sexe in ('F', 'Féminin'))

    filtres_txt = []
    if f['date_debut'] or f['date_fin']:
        filtres_txt.append(f"Période : du {f['date_debut'] or '…'} au {f['date_fin'] or '…'}")
    else:
        filtres_txt.append("Période : toutes dates")
    if f['eglise']:
        eg = Eglise.objects.filter(pk=f['eglise']).values_list('nom_eglise', flat=True).first()
        if eg:
            filtres_txt.append(f"Église : {eg}")
    if f['search']:
        filtres_txt.append(f"Recherche : {f['search']}")
    if f['telephone']:
        filtres_txt.append(f"Téléphone : {f['telephone']}")

    return render(request, 'invite_liste_etat.html', {
        'invites': lignes,
        'total': total, 'hommes': hommes, 'femmes': femmes,
        'autres': total - hommes - femmes,
        'filtres_txt': filtres_txt,
        'avec_eglise': voit_toutes_les_eglises(request),
        'eglise_filtre': f['eglise'],
        'numero_etat': "LST-INV-" + timezone.localdate().strftime('%Y%m%d'),
        'date_debut': f['date_debut'], 'date_fin': f['date_fin'],
        'search': f['search'], 'telephone': f['telephone'],
        'query_string': request.GET.urlencode(),
        'imprime_par': getattr(getattr(request.user, 'profil', None), 'nom_affichage', lambda: request.user.get_username())(),
    })


@login_required(login_url='connexion')
def invite_detail(request, pk):
    invite = get_object_or_404(invites_visibles(request), pk=pk)
    return render(request, 'invite_detail.html', {
        'invite': invite, 'title': "Invité : consultation",
    })


def connexion_allusers(request):
    """Authentifie l'utilisateur avant l'enregistrement d'un invité."""
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            profil = getattr(user, 'profil', None)
            eglise = profil.eglise if profil else None
            if eglise is None:
                messages.error(request, "Votre compte n'est associé à aucune église.")
            else:
                login(request, user)
                profil, _ = Profil.objects.get_or_create(user=user)
                if profil.mot_de_passe_a_changer and not user.is_superuser:
                    return redirect('changer_mot_de_passe_obligatoire')
                request.session['username_connecte'] = profil.nom_affichage()
                request.session['eglise_alluser_id'] = eglise.pk
                oublier_programme_invite(request)
                return redirect('invite_create_alluser')
        else:
            enregistrer_echec(request, username)
            messages.error(request, "Nom d'utilisateur ou mot de passe incorrect !!")

    return render(request, 'connexion_alluser.html', {
        'eglises': Eglise.objects.order_by('nom_eglise'),
    })

# Formulaire de création d'invité pour tous les utilisateurs
def invite_form_alluser(request):
    # Le nom complet canonique est placé en session après l'authentification.
    username_connecte = request.session.get('username_connecte', '')
    eglise_id = request.session.get('eglise_alluser_id')
    eglise = Eglise.objects.filter(pk=eglise_id).first() if eglise_id else None
    if not username_connecte or eglise is None:
        messages.error(request, "Veuillez d'abord sélectionner votre église.")
        return redirect('connexion_allusers')
    form = InviteForm()
    return render(request, 'invite_form_alluser.html', {
        'username_connecte': username_connecte,
        'eglise': eglise,
        'form': form,
    })

def _programme_en_cours(request, eglise):
    """En-tête choisi pour la saisie (d'après le programme mémorisé en session), ou None."""
    p = programme_invite_initial(request)
    if not p.get('date_programme'):
        return None
    return ProgrammeAccueil.objects.filter(
        eglise=eglise, date_programme=p['date_programme'],
        nom_programme=p.get('nom_programme') or 'Aucun',
        natureprogramme=p.get('natureprogramme') or 'Aucun').first()


def _entete_saisie_invite(request, eglise, operateur):
    programme = _programme_en_cours(request, eglise)
    return {
        'eglise': eglise, 'operateur': operateur, 'programme': programme,
        'nb_invites': programme.invites.count() if programme else None,
        'aujourdhui': timezone.localdate(),
    }


def _choix_entete(request, eglise, operateur):
    """Étape 1 de la saisie : l'en-tête. Renvoie None quand il est déjà choisi
    (ou que des invités sont envoyés) ; sinon la réponse à afficher."""
    envoi_entete = request.method == 'POST' and 'entete' in request.POST
    changer = request.method == 'GET' and 'changer' in request.GET
    if not envoi_entete and not changer and (
            request.method == 'POST' or _programme_en_cours(request, eglise)):
        return None
    form = ProgrammeAccueilForm(request.POST if envoi_entete else None)
    if envoi_entete and form.is_valid():
        programme = ProgrammeAccueil.pour(eglise, auteur=operateur, **form.cleaned_data)
        memoriser_programme_invite(request, programme)
        return redirect(request.path)
    return render(request, 'invite_entete.html', {
        'form': form, 'entete': _entete_saisie_invite(request, eglise, operateur),
        'recents': ProgrammeAccueil.objects.filter(eglise=eglise)[:5],
    })


# Formulaire de création d'invité pour tous les utilisateurs
def invite_create_alluser(request):
    username_connecte = request.session.get('username_connecte')
    eglise_id = request.session.get('eglise_alluser_id')
    eglise = Eglise.objects.filter(pk=eglise_id).first() if eglise_id else None
    if not username_connecte or eglise is None:
        # Personne ne s'est identifiée dans cette session : on ne peut pas
        # savoir qui saisit l'invité, donc on renvoie d'abord vers l'écran
        # d'identification .
        messages.error(request, "Veuillez d'abord vous identifier avant de saisir un invité.")
        return redirect('connexion_allusers')
    
    

    etape = _choix_entete(request, eglise, username_connecte)
    if etape:
        return etape

    temp_photo_inv = ''

    if request.method == 'POST':
        temp_photo_inv = request.POST.get('temp_photo_inv', '')
        restore_uploaded_file(request, 'photo_inv', temp_photo_inv)
        form = InviteForm(request.POST, request.FILES)
        if form.is_valid():
            invite = form.save(commit=False)
            invite.nom_complet = f"{invite.nom_inv} {invite.prenoms_inv}"
            # « Enregistré par » / « Modifié par » : nom de la personne identifiée
            # pour cette saisie (jamais saisi ni affiché dans le formulaire).
            tracer_auteur(request, invite, creation=True, nom=username_connecte)
            invite.eglise = eglise
            invite.programme_accueil = ProgrammeAccueil.pour(
                eglise, invite.date_programme or timezone.localdate(),
                invite.nom_programme, invite.natureprogramme, username_connecte)
            invite.save()
            cleanup_temp_file(temp_photo_inv)
            # Saisie en série : on garde Date / Nom / Nature du programme pour
            # l'invité suivant et on reste sur la page de saisie.
            memoriser_programme_invite(request, invite)
            messages.success(request, 'Invité créé avec succès.')
            return redirect('invite_create_alluser')
        else:
            messages.error(request, 'Le formulaire contient des erreurs. Veuillez vérifier les champs et réessayer.')
            temp_photo_inv = preserve_uploaded_file(request, 'photo_inv') or temp_photo_inv
    else:
        form = InviteForm(initial=programme_invite_initial(request))

    # Permet au template d'afficher un aperçu de la photo déjà envoyée (choisie dans les fichiers ou prise via l'appareil photo) lorsqu'une autre erreur
    # de validation a fait échouer le formulaire et qu'on ne veut pas obliger
    # l'utilisateur à la re-fournir.
    temp_photo_url = default_storage.url(temp_photo_inv) if temp_photo_inv else ''

    return render(request, 'invite_form_alluser.html', {
        'entete': _entete_saisie_invite(request, eglise, username_connecte),
        'form': form,
        'title': 'Nouvel invité',
        'username_connecte': username_connecte,
        'eglise': eglise,
        'temp_photo_inv': temp_photo_inv,
        'temp_photo_url': temp_photo_url,
    })   
    
# formulaire d'impression d'un invité
class InvitePrintView(LoginRequiredMixin, DetailView):
    model = Invite
    template_name = 'fiche_invite_impression.html'
    context_object_name = 'invite'

    def get_queryset(self):
        return invites_visibles(self.request)

#Fiche d'impression église

class EglisePrintView(LoginRequiredMixin, DetailView):
    model = Eglise
    template_name = "fiche_eglise_impression.html" 
    context_object_name = "eglise"

    def get_queryset(self):
        return donnees_de_eglise(Eglise.objects.select_related(
            "pasteur_actuel",
            "pasteur_second",
            "NomZone",
            "NomRegion__nom_station__nomchampsmission__typedechamp",
        ), self.request, champ='pk')
    
#fin invite_create pour les utilisateurs connectés

@login_required(login_url='connexion')
def invite_create(request):
    operateur = request.user.get_full_name() or request.user.get_username()
    etape = _choix_entete(request, eglise_de_saisie(request), operateur)
    if etape:
        return etape
    temp_photo_inv = ''
    if request.method == 'POST':
        temp_photo_inv = request.POST.get('temp_photo_inv', '')
        restore_uploaded_file(request, 'photo_inv', temp_photo_inv)
        form = InviteForm(request.POST, request.FILES)
        if form.is_valid():
            invite = form.save(commit=False)
            invite.eglise = eglise_de_saisie(request)
            invite.nom_complet = f"{invite.nom_inv} {invite.prenoms_inv}"
            tracer_auteur(request, invite, creation=True)
            invite.programme_accueil = ProgrammeAccueil.pour(
                invite.eglise, invite.date_programme or timezone.localdate(),
                invite.nom_programme, invite.natureprogramme, operateur)
            invite.save()
            cleanup_temp_file(temp_photo_inv)
            # Saisie en série : on garde Date / Nom / Nature du programme pour
            # l'invité suivant et on reste sur la page de saisie. L'utilisateur
            # revient à la liste via « Retour à la liste » (ce qui vide la mémoire).
            memoriser_programme_invite(request, invite)
            messages.success(request, 'Invité créé avec succès.')
            return redirect('invite_create')
        else:
            temp_photo_inv = preserve_uploaded_file(request, 'photo_inv') or temp_photo_inv
    else:
        form = InviteForm(initial=programme_invite_initial(request))
    return render(request, 'invite_form.html', {
        'form': form, 'title': 'Nouvel invité', 'temp_photo_inv': temp_photo_inv,
        'entete': _entete_saisie_invite(
            request, eglise_de_saisie(request),
            request.user.get_full_name() or request.user.get_username()),
    })

@login_required(login_url='connexion')
def invite_update(request, pk):
    invite = get_object_or_404(invites_visibles(request), pk=pk)
    temp_photo_inv = ''
    if request.method == 'POST':
        temp_photo_inv = request.POST.get('temp_photo_inv', '')
        restore_uploaded_file(request, 'photo_inv', temp_photo_inv)
        form = InviteForm(request.POST, request.FILES, instance=invite)
        if form.is_valid():
            invite = form.save(commit=False)
            invite.nom_complet = f"{invite.nom_inv} {invite.prenoms_inv}"
            tracer_auteur(request, invite, creation=False)
            if {'date_programme', 'nom_programme', 'natureprogramme'} & set(form.changed_data) and invite.date_programme:
                invite.programme_accueil = ProgrammeAccueil.pour(
                    invite.eglise, invite.date_programme, invite.nom_programme, invite.natureprogramme)
            invite.save()
            cleanup_temp_file(temp_photo_inv)
            messages.success(request, 'Invité mis à jour avec succès.')
            return redirect('invite_list')
        else:
            temp_photo_inv = preserve_uploaded_file(request, 'photo_inv') or temp_photo_inv
    else:
        form = InviteForm(instance=invite)
    return render(request, 'invite_form.html', {
        'form': form, 'title': 'Modifier invité', 'temp_photo_inv': temp_photo_inv,
    })


@login_required(login_url='connexion')
def invite_delete(request, pk):
    invite = get_object_or_404(donnees_de_eglise(Invite.objects.all(), request), pk=pk)
    if request.method == 'POST':
        invite.delete()
        messages.success(request, 'Invité supprimé avec succès.')
        return redirect('invite_list')
    return render(request, 'invite_confirm_delete.html', {'invite': invite})

#************************ Visite ********************************
@login_required(login_url='connexion')
def visite_list(request):
    search = request.GET.get('search', '').strip()
    respo_visiteur = request.GET.get('respo_visiteur', '').strip()
    date_visite = request.GET.get('date_visite', '').strip()

    visites = donnees_de_eglise(Visite.objects.all(), request)

    if search:
        visites = visites.filter(
            Q(date_visite__icontains=search) |
            Q(respo_visiteur__icontains=search) 
        )
    if respo_visiteur:
        visites = visites.filter(respo_visiteur__icontains=respo_visiteur)
    if date_visite:
        visites = visites.filter(date_visite__icontains=date_visite)

    visites = visites.order_by('-pk')

    return render(request, 'visite_list.html', {
        'visites': paginer(request, visites),
        'search': search,
        'respo_visiteur': respo_visiteur,
        'date_visite': date_visite,
    })

@login_required(login_url='connexion')
def visite_detail(request, pk):
    visite = objet_de_eglise(Visite, request, pk)
    form = VisiteForm(instance=visite)
    return render(request, 'visite_form.html', {
        'form': form, 'title': 'Visite : consultation',
        'visite': visite, 'readonly': True,
        'edit_url': 'visite_update', 'object_pk': visite.pk,
    })

@login_required(login_url='connexion')
def visite_create(request):
    if request.method == 'POST':
        form = VisiteForm(request.POST, request.FILES)
        if form.is_valid():
            visite = form.save(commit=False)
            visite.eglise = eglise_connectee(request)
            visite.identite_visiteur = f"{visite.identite_visiteur} {visite.membres_delegation}"
            visite.save()
            messages.success(request, 'visite créée avec succès.')
            return redirect('visite_list')
    else:
        form = VisiteForm()
    return render(request, 'visite_form.html', {'form': form, 'title': 'Nouvelle visite'})

@login_required(login_url='connexion')
def visite_update(request, pk):
    visite = objet_de_eglise(Visite, request, pk)
    if request.method == 'POST':
        form = VisiteForm(request.POST, request.FILES, instance=visite)
        if form.is_valid():
            visite = form.save(commit=False)
            visite.identite_visiteur = f"{visite.identite_visiteur} {visite.membres_delegation}"
            visite.date_visite = timezone.now()
            visite.save()
            messages.success(request, 'Visite mise à jour avec succès.')
            return redirect('visite_list')
    else:
        form = VisiteForm(instance=visite)
    return render(request, 'visite_form.html', {'form': form, 'title': 'Modifier visite'})


@login_required(login_url='connexion')
def visite_delete(request, pk):
    visite = objet_de_eglise(Visite, request, pk)
    if request.method == 'POST':
        visite.delete()
        messages.success(request, 'Visite supprimée avec succès.')
        return redirect('visite_list')
    return render(request, 'visite_confirm_delete.html', {'visite': visite})

#********************************************************


@login_required(login_url='connexion')
def _membres_filtres(request):
    """Filtres COMMUNS à la liste des membres et à son état imprimable."""
    f = {
        'search': request.GET.get('search', '').strip(),
        'statut': request.GET.get('statut', '').strip(),
        'commune': request.GET.get('commune', '').strip(),
        'travailleur': request.GET.get('travailleur', '').strip(),
        # Recherche par église : réservée à l'administrateur global (admin Django)
        'eglise': request.GET.get('eglise', '').strip() if est_admin_global(request.user) else '',
    }
    membres = membres_visibles(request)
    if f['eglise'].isdigit():
        membres = membres.filter(eglise_id=int(f['eglise']))
    if f['search']:
        membres = membres.filter(
            Q(nom_complet__icontains=f['search']) |
            Q(nom__icontains=f['search']) |
            Q(prenoms__icontains=f['search'])
        )
    if f['statut']:
        membres = membres.filter(statut__icontains=f['statut'])
    if f['commune']:
        membres = membres.filter(commune__icontains=f['commune'])
    if f['travailleur'] in ('0', '1'):
        membres = membres.filter(travailleur=f['travailleur'] == '1')
    return membres.order_by('-pk'), f


@login_required(login_url='connexion')
def membre_list(request):
    membres, f = _membres_filtres(request)
    total, hommes, femmes = effectifs_par_sexe(membres)   # 1 seule requête (total + Homme/Femme)
    return render(request, 'membre_list.html', {
        'membres': paginer(request, membres.select_related('eglise'), total=total),
        'hommes': hommes, 'femmes': femmes,
        'search': f['search'],
        'statut': f['statut'],
        'commune': f['commune'],
        'travailleur': f['travailleur'],
        'eglise_filtre': f['eglise'],
        'peut_filtrer_eglise': est_admin_global(request.user),
        'eglises_filtre': Eglise.objects.order_by('nom_eglise') if est_admin_global(request.user) else [],
        'query_string': _query_sans_page(request),
    })


@login_required(login_url='connexion')
def membre_detail(request, pk):
    membre = get_object_or_404(membres_visibles(request), pk=pk)
    form = MembreForm(instance=membre)
    return render(request, 'membre_form.html', {
        'form': form, 'title': 'Fiche du membre (consultation)',
        'membre': membre, 'readonly': True,
    })


@login_required(login_url='connexion')
def membre_create(request):
    temp_photo_membre = ''
    temp_image_cni = ''
    if request.method == 'POST':
        temp_photo_membre = request.POST.get('temp_photo_membre', '')
        temp_image_cni = request.POST.get('temp_image_cni', '')
        restore_uploaded_file(request, 'photo_membre', temp_photo_membre)
        restore_uploaded_file(request, 'image_cni', temp_image_cni)
        form = _verrouiller_ministere(request, MembreForm(request.POST, request.FILES))
        if form.is_valid():
            membre = form.save(commit=False)
            if _ministere_impose(request):
                membre.ministere_abrege = _ministere_impose(request)
            membre.eglise = eglise_connectee(request)
            membre.nom_complet = f"{membre.nom} {membre.prenoms}"
            if membre.date_nais:
                today = date.today()
                membre.age = today.year - membre.date_nais.year - (
                    (today.month, today.day) < (membre.date_nais.month, membre.date_nais.day)
                )
            tracer_auteur(request, membre, creation=True)
            if sauvegarder_ou_signaler(form, membre):
                cleanup_temp_file(temp_photo_membre)
                cleanup_temp_file(temp_image_cni)
                messages.success(request, 'Membre créé avec succès.')
                return redirect('membre_list')
        # formulaire invalide OU refus de la base : on réaffiche la saisie
        temp_photo_membre = preserve_uploaded_file(request, 'photo_membre') or temp_photo_membre
        temp_image_cni = preserve_uploaded_file(request, 'image_cni') or temp_image_cni
    else:
        form = _verrouiller_ministere(request, MembreForm())
    return render(request, 'membre_form.html', {
        'form': form, 'title': 'Nouveau membre',
        'temp_photo_membre': temp_photo_membre, 'temp_image_cni': temp_image_cni,
    })


@login_required(login_url='connexion')
def membre_update(request, pk):
    membre = get_object_or_404(membres_visibles(request), pk=pk)
    temp_photo_membre = ''
    temp_image_cni = ''
    if request.method == 'POST':
        temp_photo_membre = request.POST.get('temp_photo_membre', '')
        temp_image_cni = request.POST.get('temp_image_cni', '')
        restore_uploaded_file(request, 'photo_membre', temp_photo_membre)
        restore_uploaded_file(request, 'image_cni', temp_image_cni)
        form = _verrouiller_ministere(request, MembreForm(request.POST, request.FILES, instance=membre))
        if form.is_valid():
            membre = form.save(commit=False)
            if _ministere_impose(request):
                membre.ministere_abrege = _ministere_impose(request)
            membre.nom_complet = f"{membre.nom} {membre.prenoms}"
            membre.eglise = eglise_connectee(request)
            if membre.date_nais:
                today = date.today()
                membre.age = today.year - membre.date_nais.year - (
                    (today.month, today.day) < (membre.date_nais.month, membre.date_nais.day)
                )
            tracer_auteur(request, membre, creation=False)
            if sauvegarder_ou_signaler(form, membre):
                cleanup_temp_file(temp_photo_membre)
                cleanup_temp_file(temp_image_cni)
                messages.success(request, 'Membre mis à jour avec succès.')
                return redirect('membre_list')
        temp_photo_membre = preserve_uploaded_file(request, 'photo_membre') or temp_photo_membre
        temp_image_cni = preserve_uploaded_file(request, 'image_cni') or temp_image_cni
    else:
        form = _verrouiller_ministere(request, MembreForm(instance=membre))
    return render(request, 'membre_form.html', {
        'form': form, 'title': 'Modifier membre', 'membre': membre,
        'temp_photo_membre': temp_photo_membre, 'temp_image_cni': temp_image_cni,
    })


@login_required(login_url='connexion')
def membre_delete(request, pk):
    membre = get_object_or_404(membres_visibles(request), pk=pk)
    if request.method == 'POST':
        membre.delete()
        messages.success(request, 'Membre supprimé avec succès.')
        return redirect('membre_list')
    return render(request, 'membre_confirm_delete.html', {'membre': membre})


def _pasteurs_filtres(request):
    """Filtres COMMUNS à la liste des pasteurs et à son état imprimable.

    Les pasteurs sont limités à l'église connectée (admin d'église, ou église active du
    profil Utilisateur) ; seul le superutilisateur voit ceux de toutes les églises.
    Les décorateurs de contrôle d'accès sont portés par les vues appelantes."""
    search = request.GET.get('search', '').strip()
    pasteurs = donnees_de_eglise(Pasteur.objects.all(), request)

    # Recherche sur le nom, les prénoms et le titre. Chaque mot saisi doit se
    # retrouver dans l'un de ces champs : « Pasteur Kouassi » ou « Kouassi Jean »
    # fonctionnent donc aussi.
    for mot in search.split():
        pasteurs = pasteurs.filter(
            Q(nom_pst__icontains=mot) |
            Q(prenoms_pst__icontains=mot) |
            Q(titre__icontains=mot)
        )
    # Dernier enregistrement en premier
    return pasteurs.order_by('-pk'), search

#====Filtrer pasteur par eglise si admin_eglise connecté =========
@login_required(login_url='connexion')
@pasteur_access_required
def pasteur_list(request):
    
    pasteurs, search = _pasteurs_filtres(request)
    return render(request, 'pasteur_list.html', {
        'pasteurs': paginer(request, pasteurs),
        'search': search,
        'query_string': _query_sans_page(request),
    })


@login_required(login_url='connexion')
@pasteur_access_required
@pasteur_introuvable_redirige
def pasteur_detail(request, pk):
    pasteur = objet_de_eglise(Pasteur, request, pk)
    form = PasteurForm(instance=pasteur)
    return render(request, 'pasteur_form.html', {
        'form': form, 'title': 'Fiche du pasteur (consultation)',
        'pasteur': pasteur, 'readonly': True,
        'peut_imprimer_chrono': peut_imprimer_chronologie(request.user),
        **enfants_du_pasteur(pasteur),
    })


@login_required(login_url='connexion')
@pasteur_access_required
@pasteur_introuvable_redirige
def pasteur_fiche_imprimer(request, pk):
    
    pasteur = objet_de_eglise(Pasteur, request, pk)
    return render(request, 'rapport_pasteur_print.html', {
        'pasteur': pasteur,
        'sous_titre': f"Fiche du pasteur — éditée le {timezone.localdate().strftime('%d/%m/%Y')}",
        **enfants_du_pasteur(pasteur),
        'affectations': Affectation.objects.filter(pasteur=pasteur)
                                           .select_related('eglise').order_by('-idaffectation'),
    })

#--------Affectation automatique du pasteur ---------------------
def _est_admin_eglise_strict(request):
    profil = getattr(request.user, 'profil', None)
    return bool(profil and profil.role == Profil.ROLE_ADMIN_EGLISE
                and profil.eglise_id)


def _affecter_pasteur_a_eglise(pasteur, eglise):
    """Affectation EN COURS, dates de début et de fin laissées vides."""
    if Affectation.objects.filter(pasteur=pasteur, eglise=eglise,
                                  anneefin__isnull=True).exists():
        return
    # La fonction du pasteur et celle de l'affectation n'ont pas la même casse
    # ('Pasteur Auxiliaire' / 'Pasteur auxiliaire') : on fait correspondre sans tenir compte de la casse.
    correspondance = {f.lower(): f for f, _ in Affectation.fonction_choices}
    fonction = correspondance.get((pasteur.fonction or '').lower(),
                                  'Pasteur auxiliaire')
    Affectation.objects.create(
        pasteur=pasteur,
        eglise=eglise,
        fonction=fonction,
        ChampsMission=getattr(eglise, 'champ_liee', None),
        anneedebut=None,
        anneefin=None,
    )

@login_required(login_url='connexion')
@pasteur_access_required
def pasteur_create(request):
    temp_photo_pst = ''
    temp_photo_epouse = ''
    if request.method == 'POST':
        temp_photo_pst = request.POST.get('temp_photo_pst', '')
        temp_photo_epouse = request.POST.get('temp_photo_epouse', '')
        # Réinjecte une photo précédemment envoyée si l'utilisateur n'en a pas
        # re-sélectionné une nouvelle à cette tentative (cf. AppInvite/utils.py)
        restore_uploaded_file(request, 'photo_pst', temp_photo_pst)
        restore_uploaded_file(request, 'photo_epouse', temp_photo_epouse)
        form = PasteurForm(request.POST, request.FILES)
        if form.is_valid():
            pasteur = form.save(commit=False)
            eglise = eglise_connectee(request)
            pasteur.eglise = eglise_connectee(request)
            pasteur.nom_complet = f"{pasteur.nom_pst} {pasteur.prenoms_pst}"
            tracer_auteur(request, pasteur, creation=True)
            with transaction.atomic():
                enregistre = sauvegarder_ou_signaler(form, pasteur)
                if enregistre and _est_admin_eglise_strict(request):
                    _affecter_pasteur_a_eglise(pasteur, eglise)
            if enregistre:      # un seul enregistrement (l'ancien code sauvegardait le pasteur deux fois)
                cleanup_temp_file(temp_photo_pst)
                cleanup_temp_file(temp_photo_epouse)
                messages.success(request, 'Pasteur créé avec succès.')
                return _redirection_apres_pasteur(request, pasteur)            

        temp_photo_pst = preserve_uploaded_file(request, 'photo_pst') or temp_photo_pst
        temp_photo_epouse = preserve_uploaded_file(request, 'photo_epouse') or temp_photo_epouse
    else:
        form = PasteurForm()
    return render(request, 'pasteur_form.html', {
        'form': form, 'title': 'Nouveau pasteur',
        'temp_photo_pst': temp_photo_pst, 'temp_photo_epouse': temp_photo_epouse,
    })


@login_required(login_url='connexion')
@pasteur_access_required
@pasteur_introuvable_redirige
def pasteur_update(request, pk):
    pasteur = objet_de_eglise(Pasteur, request, pk)
    temp_photo_pst = ''
    temp_photo_epouse = ''
    if request.method == 'POST':
        temp_photo_pst = request.POST.get('temp_photo_pst', '')
        temp_photo_epouse = request.POST.get('temp_photo_epouse', '')
        restore_uploaded_file(request, 'photo_pst', temp_photo_pst)
        restore_uploaded_file(request, 'photo_epouse', temp_photo_epouse)
        form = PasteurForm(request.POST, request.FILES, instance=pasteur)
        if form.is_valid():
            pasteur = form.save(commit=False)
            pasteur.nom_complet = f"{pasteur.nom_pst} {pasteur.prenoms_pst}"
            tracer_auteur(request, pasteur, creation=False)
            if sauvegarder_ou_signaler(form, pasteur):
                cleanup_temp_file(temp_photo_pst)
                cleanup_temp_file(temp_photo_epouse)
                messages.success(request, 'Pasteur mis à jour avec succès.')
                return _redirection_apres_pasteur(request, pasteur)
        temp_photo_pst = preserve_uploaded_file(request, 'photo_pst') or temp_photo_pst
        temp_photo_epouse = preserve_uploaded_file(request, 'photo_epouse') or temp_photo_epouse
    else:
        form = PasteurForm(instance=pasteur)
    return render(request, 'pasteur_form.html', {
        'form': form, 'title': 'Modifier pasteur', 'pasteur': pasteur,
        'temp_photo_pst': temp_photo_pst, 'temp_photo_epouse': temp_photo_epouse,
        **enfants_du_pasteur(pasteur),
    })


@login_required(login_url='connexion')
@pasteur_access_required
@pasteur_introuvable_redirige
def pasteur_delete(request, pk):
    pasteur = objet_de_eglise(Pasteur, request, pk)
    if request.method == 'POST':
        pasteur.delete()
        messages.success(request, 'Pasteur supprimé avec succès.')
        return redirect('pasteur_list')
    return render(request, 'pasteur_confirm_delete.html', {'pasteur': pasteur})


@login_required(login_url='connexion')
def responsable_du_champ_list(request):
    search = request.GET.get('search', '').strip()
    designation = request.GET.get('designation', '').strip()
    nom_pasteur = request.GET.get('nom_pasteur', '').strip()
    zone_el = request.GET.get('zone_el', '').strip()
    region_miss = request.GET.get('region_miss', '').strip()

    responsables = donnees_de_eglise(ResponsableDuChamp.objects.all(), request)

    if search:
        responsables = responsables.filter(
            Q(designation__icontains=search) |
            Q(nom_pasteur__icontains=search) |
            Q(zone_el__icontains=search) |
            Q(region_miss__icontains=search)
        )
    if designation:
        responsables = responsables.filter(designation__icontains=designation)
    if nom_pasteur:
        responsables = responsables.filter(nom_pasteur__icontains=nom_pasteur)
    if zone_el:
        responsables = responsables.filter(zone_el__icontains=zone_el)
    if region_miss:
        responsables = responsables.filter(region_miss__icontains=region_miss)

    responsables = responsables.order_by('-pk')

    return render(request, 'responsable_du_champ_list.html', {
        'responsables': paginer(request, responsables),
        'search': search,
        'designation': designation,
        'nom_pasteur': nom_pasteur,
        'zone_el': zone_el,
        'region_miss': region_miss,
    })


@login_required(login_url='connexion')
def responsable_du_champ_detail(request, pk):
    responsable = objet_de_eglise(ResponsableDuChamp, request, pk)
    form = ResponsableDuChampForm(instance=responsable)
    return render(request, 'responsable_du_champ_form.html', {
        'form': form, 'title': 'Responsable du champ : consultation',
        'responsable': responsable, 'readonly': True,
        'edit_url': 'responsable_du_champ_update', 'object_pk': responsable.pk,
    })


@login_required(login_url='connexion')
def responsable_du_champ_create(request):
    if request.method == 'POST':
        form = ResponsableDuChampForm(request.POST)
        if form.is_valid():
            responsable = form.save(commit=False)
            responsable.eglise = eglise_connectee(request)
            responsable.save()
            messages.success(request, 'Responsable du champ créé avec succès.')
            return redirect('responsable_du_champ_list')
    else:
        form = ResponsableDuChampForm()
    return render(request, 'responsable_du_champ_form.html', {'form': form, 'title': 'Nouveau responsable du champ'})


@login_required(login_url='connexion')
def responsable_du_champ_update(request, pk):
    responsable = objet_de_eglise(ResponsableDuChamp, request, pk)
    if request.method == 'POST':
        form = ResponsableDuChampForm(request.POST, instance=responsable)
        if form.is_valid():
            form.save()
            messages.success(request, 'Responsable du champ mis à jour avec succès.')
            return redirect('responsable_du_champ_list')
    else:
        form = ResponsableDuChampForm(instance=responsable)
    return render(request, 'responsable_du_champ_form.html', {'form': form, 'title': 'Modifier responsable du champ'})


@login_required(login_url='connexion')
def responsable_du_champ_delete(request, pk):
    responsable = objet_de_eglise(ResponsableDuChamp, request, pk)
    if request.method == 'POST':
        responsable.delete()
        messages.success(request, 'Responsable du champ supprimé avec succès.')
        return redirect('responsable_du_champ_list')
    return render(request, 'responsable_du_champ_confirm_delete.html', {'responsable': responsable})


@login_required(login_url='connexion')
def naissance_list(request):
    search = request.GET.get('search', '').strip()
    sexe = request.GET.get('sexe', '').strip()
    nom_complet_enf = request.GET.get('nom_complet_enf', '').strip()
    nom_complet_pr = request.GET.get('nom_complet_pr', '').strip()
    enregistre_par = request.GET.get('enregistre_par', '').strip()

    naissances = donnees_de_eglise(Naissance.objects.all(), request)

    if search:
        naissances = naissances.filter(
            Q(nom_complet_enf__icontains=search) |
            Q(nom_complet_pr__icontains=search) |
            Q(nom_complet_mr__icontains=search) |
            Q(enregistre_par__icontains=search)
        )
    if sexe:
        naissances = naissances.filter(sexe__icontains=sexe)
    if nom_complet_enf:
        naissances = naissances.filter(nom_complet_enf__icontains=nom_complet_enf)
    if nom_complet_pr:
        naissances = naissances.filter(nom_complet_pr__icontains=nom_complet_pr)
    if enregistre_par:
        naissances = naissances.filter(enregistre_par__icontains=enregistre_par)

    naissances = naissances.order_by('-pk')

    return render(request, 'naissance_list.html', {
        'naissances': paginer(request, naissances),
        'search': search,
        'sexe': sexe,
        'nom_complet_enf': nom_complet_enf,
        'nom_complet_pr': nom_complet_pr,
        'enregistre_par': enregistre_par,
    })


@login_required(login_url='connexion')
def naissance_detail(request, pk):
    naissance = objet_de_eglise(Naissance, request, pk)
    form = NaissanceForm(instance=naissance)
    return render(request, 'naissance_form.html', {
        'form': form, 'title': 'Naissance : consultation',
        'naissance': naissance, 'readonly': True,
        'edit_url': 'naissance_update', 'object_pk': naissance.pk,
    })


@login_required(login_url='connexion')
def naissance_create(request):
    if request.method == 'POST':
        form = NaissanceForm(request.POST)
        if form.is_valid():
            naissance = form.save(commit=False)
            naissance.eglise = eglise_connectee(request)
            tracer_auteur(request, naissance, creation=True)
            naissance.save()
            messages.success(request, 'Naissance créée avec succès.')
            return redirect('naissance_list')
    else:
        form = NaissanceForm()
    return render(request, 'naissance_form.html', {'form': form, 'title': 'Nouvelle naissance'})


@login_required(login_url='connexion')
def naissance_update(request, pk):
    naissance = objet_de_eglise(Naissance, request, pk)
    if request.method == 'POST':
        form = NaissanceForm(request.POST, instance=naissance)
        if form.is_valid():
            naissance = form.save(commit=False)
            tracer_auteur(request, naissance, creation=False)
            naissance.save()
            messages.success(request, 'Naissance mise à jour avec succès.')
            return redirect('naissance_list')
    else:
        form = NaissanceForm(instance=naissance)
    return render(request, 'naissance_form.html', {'form': form, 'title': 'Modifier naissance'})


@login_required(login_url='connexion')
def naissance_delete(request, pk):
    naissance = objet_de_eglise(Naissance, request, pk)
    if request.method == 'POST':
        naissance.delete()
        messages.success(request, 'Naissance supprimée avec succès.')
        return redirect('naissance_list')
    return render(request, 'naissance_confirm_delete.html', {'naissance': naissance})


@login_required(login_url='connexion')
def mariage_list(request):
    search = request.GET.get('search', '').strip()
    nom_complet_fr = request.GET.get('nom_complet_fr', '').strip()
    nom_complet_sr = request.GET.get('nom_complet_sr', '').strip()
    eglise_fr = request.GET.get('eglise_fr', '').strip()
    eglise_sr = request.GET.get('eglise_sr', '').strip()
    lieu_mar = request.GET.get('lieu_mar', '').strip()
    beni_par = request.GET.get('beni_par', '').strip()

    mariages = donnees_de_eglise(Mariage.objects.all(), request)

    if search:
        mariages = mariages.filter(
            Q(nom_complet_fr__icontains=search) |
            Q(nom_complet_sr__icontains=search) |
            Q(eglise_fr__icontains=search) |
            Q(eglise_sr__icontains=search) |
            Q(lieu_mar__icontains=search) |
            Q(beni_par__icontains=search)
        )
    if nom_complet_fr:
        mariages = mariages.filter(nom_complet_fr__icontains=nom_complet_fr)
    if nom_complet_sr:
        mariages = mariages.filter(nom_complet_sr__icontains=nom_complet_sr)
    if eglise_fr:
        mariages = mariages.filter(eglise_fr__icontains=eglise_fr)
    if eglise_sr:
        mariages = mariages.filter(eglise_sr__icontains=eglise_sr)
    if lieu_mar:
        mariages = mariages.filter(lieu_mar__icontains=lieu_mar)
    if beni_par:
        mariages = mariages.filter(beni_par__icontains=beni_par)

    mariages = mariages.order_by('-pk')

    return render(request, 'mariage_list.html', {
        'mariages': paginer(request, mariages),
        'search': search,
        'nom_complet_fr': nom_complet_fr,
        'nom_complet_sr': nom_complet_sr,
        'eglise_fr': eglise_fr,
        'eglise_sr': eglise_sr,
        'lieu_mar': lieu_mar,
        'beni_par': beni_par,
    })


@login_required(login_url='connexion')
def mariage_detail(request, pk):
    mariage = objet_de_eglise(Mariage, request, pk)
    form = MariageForm(instance=mariage)
    return render(request, 'mariage_form.html', {
        'form': form, 'title': 'Mariage : consultation',
        'mariage': mariage, 'readonly': True,
        'edit_url': 'mariage_update', 'object_pk': mariage.pk,
    })


@login_required(login_url='connexion')
def mariage_create(request):
    if request.method == 'POST':
        form = MariageForm(request.POST)
        if form.is_valid():
            mariage = form.save(commit=False)
            mariage.eglise = eglise_connectee(request)
            tracer_auteur(request, mariage, creation=True)
            mariage.save()
            messages.success(request, 'Mariage créé avec succès.')
            return redirect('mariage_list')
    else:
        form = MariageForm()
    return render(request, 'mariage_form.html', {'form': form, 'title': 'Nouveau mariage'})


@login_required(login_url='connexion')
def mariage_update(request, pk):
    mariage = objet_de_eglise(Mariage, request, pk)
    if request.method == 'POST':
        form = MariageForm(request.POST, instance=mariage)
        if form.is_valid():
            mariage = form.save(commit=False)
            tracer_auteur(request, mariage, creation=False)
            mariage.save()
            messages.success(request, 'Mariage mis à jour avec succès.')
            return redirect('mariage_list')
    else:
        form = MariageForm(instance=mariage)
    return render(request, 'mariage_form.html', {'form': form, 'title': 'Modifier mariage'})


@login_required(login_url='connexion')
def mariage_delete(request, pk):
    mariage = objet_de_eglise(Mariage, request, pk)
    if request.method == 'POST':
        mariage.delete()
        messages.success(request, 'Mariage supprimé avec succès.')
        return redirect('mariage_list')
    return render(request, 'mariage_confirm_delete.html', {'mariage': mariage})


@login_required(login_url='connexion')
def enfant_protege_list(request):
    search = request.GET.get('search', '').strip()
    nom_prenoms_enfadop = request.GET.get('nom_prenoms_enfadop', '').strip()
    sexe = request.GET.get('sexe', '').strip()
    profession_enf = request.GET.get('profession_enf', '').strip()
    vit_aveclafamille = request.GET.get('vit_aveclafamille', '').strip()

    enfants_proteges = donnees_de_eglise(EnfantProtege.objects.select_related('pasteur'), request)

    if search:
        enfants_proteges = enfants_proteges.filter(
            Q(nom_prenoms_enfadop__icontains=search) |
            Q(profession_enf__icontains=search)
        )
    if nom_prenoms_enfadop:
        enfants_proteges = enfants_proteges.filter(nom_prenoms_enfadop__icontains=nom_prenoms_enfadop)
    if sexe:
        enfants_proteges = enfants_proteges.filter(sexe__icontains=sexe)
    if profession_enf:
        enfants_proteges = enfants_proteges.filter(profession_enf__icontains=profession_enf)
    if vit_aveclafamille:
        if vit_aveclafamille.lower() == 'oui':
            enfants_proteges = enfants_proteges.filter(vit_aveclafamille=True)
        elif vit_aveclafamille.lower() == 'non':
            enfants_proteges = enfants_proteges.filter(vit_aveclafamille=False)

    enfants_proteges = enfants_proteges.order_by('-pk')

    return render(request, 'enfant_protege_list.html', {
        'enfants_proteges': paginer(request, enfants_proteges),
        'search': search,
        'nom_prenoms_enfadop': nom_prenoms_enfadop,
        'sexe': sexe,
        'profession_enf': profession_enf,
        'vit_aveclafamille': vit_aveclafamille,
    })


@login_required(login_url='connexion')
def enfant_protege_detail(request, pk):
    enfant_protege = objet_de_eglise(EnfantProtege, request, pk)
    form = EnfantProtegeForm(instance=enfant_protege)
    _preparer_pasteur_pere(form, request, 'pasteur')
    return render(request, 'enfant_protege_form.html', {
        'form': form, 'title': 'Enfant protégé : consultation',
        'enfant_protege': enfant_protege, 'readonly': True,
        'edit_url': 'enfant_protege_update', 'object_pk': enfant_protege.pk,
    })


@login_required(login_url='connexion')
def enfant_protege_create(request):
    if request.method == 'POST':
        form = EnfantProtegeForm(request.POST)
        _preparer_pasteur_pere_verrouille(form, request, 'pasteur')
        if form.is_valid():
            enfant_protege = form.save(commit=False)
            enfant_protege.eglise = eglise_connectee(request)
            enfant_protege.save()
            messages.success(request, 'Enfant protégé créé avec succès.')
            return _retour(request, 'enfant_protege_list')
    else:
        form = EnfantProtegeForm(initial=_pasteur_initial(request, 'pasteur'))
    _preparer_pasteur_pere_verrouille(form, request, 'pasteur')
    return render(request, 'enfant_protege_form.html', {'form': form, 'title': 'Nouvel enfant protégé'})


@login_required(login_url='connexion')
def enfant_protege_update(request, pk):
    enfant_protege = objet_de_eglise(EnfantProtege, request, pk)
    if request.method == 'POST':
        form = EnfantProtegeForm(request.POST, instance=enfant_protege)
        _preparer_pasteur_pere(form, request, 'pasteur')
        if form.is_valid():
            form.save()
            messages.success(request, 'Enfant protégé mis à jour avec succès.')
            return _retour(request, 'enfant_protege_list')
    else:
        form = EnfantProtegeForm(instance=enfant_protege)
    _preparer_pasteur_pere(form, request, 'pasteur')
    return render(request, 'enfant_protege_form.html', {'form': form, 'title': 'Modifier enfant protégé'})


@login_required(login_url='connexion')
def enfant_protege_delete(request, pk):
    enfant_protege = objet_de_eglise(EnfantProtege, request, pk)
    if request.method == 'POST':
        enfant_protege.delete()
        messages.success(request, 'Enfant protégé supprimé avec succès.')
        return _retour(request, 'enfant_protege_list')
    return render(request, 'enfant_protege_confirm_delete.html', {'enfant_protege': enfant_protege})


@login_required(login_url='connexion')
def enfant_legitime_list(request):
    search = request.GET.get('search', '').strip()
    sexe = request.GET.get('sexe', '').strip()
    nom_prenoms_enfleg = request.GET.get('nom_prenoms_enfleg', '').strip()
    profession_enf = request.GET.get('profession_enf', '').strip()
    vit_aveclafamille = request.GET.get('vit_aveclafamille', '').strip()

    enfants_legitimes = donnees_de_eglise(EnfantLegitime.objects.select_related('pasteur'), request)

    if search:
        enfants_legitimes = enfants_legitimes.filter(
            Q(nom_prenoms_enfleg__icontains=search) |
            Q(profession_enf__icontains=search)
        )
    if sexe:
        enfants_legitimes = enfants_legitimes.filter(sexe__icontains=sexe)
    if nom_prenoms_enfleg:
        enfants_legitimes = enfants_legitimes.filter(nom_prenoms_enfleg__icontains=nom_prenoms_enfleg)
    if profession_enf:
        enfants_legitimes = enfants_legitimes.filter(profession_enf__icontains=profession_enf)
    if vit_aveclafamille:
        if vit_aveclafamille.lower() == 'oui':
            enfants_legitimes = enfants_legitimes.filter(vit_aveclafamille=True)
        elif vit_aveclafamille.lower() == 'non':
            enfants_legitimes = enfants_legitimes.filter(vit_aveclafamille=False)

    enfants_legitimes = enfants_legitimes.order_by('-pk')

    return render(request, 'enfant_legitime_list.html', {
        'enfants_legitimes': paginer(request, enfants_legitimes),
        'search': search,
        'sexe': sexe,
        'nom_prenoms_enfleg': nom_prenoms_enfleg,
        'profession_enf': profession_enf,
        'vit_aveclafamille': vit_aveclafamille,
    })


@login_required(login_url='connexion')
def enfant_legitime_detail(request, pk):
    enfant_legitime = objet_de_eglise(EnfantLegitime, request, pk)
    form = EnfantLegitimeForm(instance=enfant_legitime)
    _preparer_pasteur_pere(form, request, 'pasteur')
    return render(request, 'enfant_legitime_form.html', {
        'form': form, 'title': 'Enfant légitime : consultation',
        'enfant_legitime': enfant_legitime, 'readonly': True,
        'edit_url': 'enfant_legitime_update', 'object_pk': enfant_legitime.pk,
    })


@login_required(login_url='connexion')
def enfant_legitime_create(request):
    if request.method == 'POST':
        form = EnfantLegitimeForm(request.POST)
        _preparer_pasteur_pere_verrouille(form, request, 'pasteur')
        if form.is_valid():
            enfant_legitime = form.save(commit=False)
            enfant_legitime.eglise = eglise_connectee(request)
            enfant_legitime.save()
            messages.success(request, 'Enfant légitime créé avec succès.')
            return _retour(request, 'enfant_legitime_list')
    else:
        form = EnfantLegitimeForm(initial=_pasteur_initial(request, 'pasteur'))
    _preparer_pasteur_pere_verrouille(form, request, 'pasteur')
    return render(request, 'enfant_legitime_form.html', {'form': form, 'title': 'Nouvel enfant légitime'})


@login_required(login_url='connexion')
def enfant_legitime_update(request, pk):
    enfant_legitime = objet_de_eglise(EnfantLegitime, request, pk)
    if request.method == 'POST':
        form = EnfantLegitimeForm(request.POST, instance=enfant_legitime)
        _preparer_pasteur_pere(form, request, 'pasteur')
        if form.is_valid():
            form.save()
            messages.success(request, 'Enfant légitime mis à jour avec succès.')
            return _retour(request, 'enfant_legitime_list')
    else:
        form = EnfantLegitimeForm(instance=enfant_legitime)
    _preparer_pasteur_pere(form, request, 'pasteur')
    return render(request, 'enfant_legitime_form.html', {'form': form, 'title': 'Modifier enfant légitime'})


@login_required(login_url='connexion')
def enfant_legitime_delete(request, pk):
    enfant_legitime = objet_de_eglise(EnfantLegitime, request, pk)
    if request.method == 'POST':
        enfant_legitime.delete()
        messages.success(request, 'Enfant légitime supprimé avec succès.')
        return _retour(request, 'enfant_legitime_list')
    return render(request, 'enfant_legitime_confirm_delete.html', {'enfant_legitime': enfant_legitime})

#*********************************************************** RAPPORT A IMPIRMER --------------------------------------------------------#

@login_required(login_url='connexion')
@pasteur_access_required
def pasteur_rapport_list(request):
    search = request.GET.get('search', '').strip()
    eglise = eglise_connectee(request)
    pasteurs = donnees_de_eglise(Pasteur.objects.all(), request)

    if search:
        pasteurs = pasteurs.filter(
            Q(nom_pst__icontains=search) |
            Q(prenoms_pst__icontains=search)
        )

    return render(request, 'rapport_pasteur_list.html', {
        'pasteurs': paginer(request, pasteurs.order_by('-pk')),
        'search': search,
    })
#-----------Rapport etat--------------
# -----Rapport d'un pasteur avec ses enfants légitimes, enfants protégés et enfants adoptifs et ses affectations-------
@login_required(login_url='connexion')
@pasteur_access_required
def pasteur_rapport(request, pk):
    pasteurs = Pasteur.objects.all() if request.user.is_superuser else Pasteur.objects.filter(
        Q(eglises_pasteur_actuel=eglise_connectee(request)) |
        Q(eglises_pasteur_second=eglise_connectee(request)) |
        Q(affectation__eglise=eglise_connectee(request))
    ).distinct()
    pasteur = get_object_or_404(pasteurs, pk=pk)
    return render(request, 'rapport_pasteur_print.html', {
        'pasteur': pasteur,
        'enfants_legitimes': EnfantLegitime.objects.filter(pasteur=pk),
        'enfants_proteges':  EnfantProtege.objects.filter(pasteur=pk),
        'enfants_adoptifs':  EnfantAdoptif.objects.filter(pasteur=pk),
        'affectations': donnees_de_eglise(Affectation.objects.filter(pasteur=pk), request),
    })

#-------rapport d'un parcours missionnaire  -----------------------
@login_required(login_url='connexion')  
def rapport_parcours_missionnaire(request):
    affectations = donnees_de_eglise(Affectation.objects.select_related('pasteur', 'eglise'), request)

    pasteur = request.GET.get('pasteur')
    debut_mission = request.GET.get('debut_mission')
    fin_mission = request.GET.get('fin_mission')

    if pasteur:
        # Traverser la FK → chercher dans le champ nom du modèle Pasteur
        affectations = affectations.filter(pasteur__nom_complet__icontains=pasteur)  # ✅

    if debut_mission:
        date_debut = parse_date_fr(debut_mission)
        if date_debut:
            affectations = affectations.filter(anneedebut__gte=date_debut)

    if fin_mission:
        date_fin = parse_date_fr(fin_mission)
        if date_fin:
            affectations = affectations.filter(anneefin__lte=date_fin)

    context = {
        'affectations': paginer(request, affectations.order_by('-pk')),
        'pasteur': pasteur,
        'debut_mission': debut_mission,
        'fin_mission': fin_mission,
    }
    return render(request, 'rapport_parcours_missionnaire.html', context)
#----------------- rapport Chronologique des affectations d'une eglise  --------------------

#-----------------------------rapport chronopastoral et calcul des effectifs d 'une eglise  -----------------------------

@login_required(login_url='connexion')
def rapport_chronopastoral_eglise(request, pk):
    eglise = get_object_or_404(donnees_de_eglise(Eglise.objects.all(), request, champ='pk'), pk=pk)

    # On limite aux membres de cette église
    membres = Membre.objects.filter(eglise=eglise)

    # --- Ligne "Membres" ---
    hommes = membres.filter(sexe='Masculin', age__gte=18).count()
    femmes = membres.filter(sexe='Féminin', age__gte=18).count()
    total1 = hommes + femmes

    garcons = membres.filter(sexe='Masculin', age__lt=18).count()
    filles = membres.filter(sexe='Féminin', age__lt=18).count()
    total2 = garcons + filles

    totaux_membres = total1 + total2

    # --- Ligne "Baptisés" ---
    baptises = membres.filter(baptise=True)

    b_hommes = baptises.filter(sexe='Masculin', age__gte=18).count()
    b_femmes = baptises.filter(sexe='Féminin', age__gte=18).count()
    b_total1 = b_hommes + b_femmes

    b_garcons = baptises.filter(sexe='Masculin', age__lt=18).count()
    b_filles = baptises.filter(sexe='Féminin', age__lt=18).count()
    b_total2 = b_garcons + b_filles

    b_totaux = b_total1 + b_total2

    # --- Nombre général par type d'église (champ correct : "type") ---
    nb_eglise_maison = membres.filter(eglise__type='Eglise de Maison').count()
    nb_eglise_annexe = membres.filter(eglise__type='Eglise Annexe').count()

    context = {
        'eglise': eglise,

        'hommes': hommes,
        'femmes': femmes,
        'total1': total1,
        'garcons': garcons,
        'filles': filles,
        'total2': total2,
        'totaux_membres': totaux_membres,

        'b_hommes': b_hommes,
        'b_femmes': b_femmes,
        'b_total1': b_total1,
        'b_garcons': b_garcons,
        'b_filles': b_filles,
        'b_total2': b_total2,
        'b_totaux': b_totaux,

        'nb_eglise_maison': nb_eglise_maison,
        'nb_eglise_annexe': nb_eglise_annexe,
    }

    return render(request, 'rapport_chronopastoral_eglise.html', context)


# =====================================================================
#  PARCOURS SPIRITUEL : Cours de baptême / Baptisé / Discipolat
# =====================================================================

def _promouvoir_invite(request, invite_id, modele_source, modele_cible):
    """Vérifie qu'un ID saisi correspond bien à un enregistrement existant
    de `modele_source` (visible pour l'église connectée) et qu'il n'est pas
    déjà présent dans `modele_cible`. Retourne (source, message_erreur)."""
    invite_id = (invite_id or '').strip()
    if not invite_id or not invite_id.isdigit():
        return None, "Veuillez rechercher un invité par son ID avant d'enregistrer."
    champ_pk = modele_source._meta.pk.name
    source = donnees_de_eglise(modele_source.objects.all(), request).filter(**{champ_pk: invite_id}).first()
    if not source:
        return None, (
            f"Aucun invité avec l'ID {invite_id} n'a été trouvé dans « "
            f"{modele_source._meta.verbose_name} ». Vérifiez l'ID ou l'étape précédente du parcours."
        )
    if modele_cible.objects.filter(pk=source.pk).exists():
        return None, f"Cet invité (ID {invite_id}) est déjà enregistré à cette étape."
    return source, None


def _copier_champs_invite(cible, source):
    """Copie tous les champs hérités de Invite depuis `source` vers `cible`
    (promotion MTI) : la donnée d'identité provient uniquement de la
    fiche source trouvée par ID, jamais de ce qui a pu être tapé/modifié
    dans le formulaire, pour éviter toute erreur de saisie."""
    # Performance : pour une clé étrangère (ex. l'église) on copie l'identifiant
    # (`attname`) au lieu de lire `source.eglise`, qui déclenchait une requête par
    # personne ; l'objet lié n'est recopié que s'il est déjà chargé en mémoire.
    for champ in Invite._meta.fields:
        setattr(cible, champ.attname, getattr(source, champ.attname))
        if champ.is_relation and champ.is_cached(source):
            champ.set_cached_value(cible, champ.get_cached_value(source))
    cible.invite_id = source.pk


@login_required(login_url='connexion')
def recherche_invite_parcours(request):
    """Endpoint AJAX utilisé par les formulaires de création de
    CoursBapteme / Baptise / Discipolat : recherche un invité par son ID et
    renvoie ses informations d'identité pour pré-remplissage automatique."""
    invite_id = request.GET.get('invite_id', '').strip()
    etape = request.GET.get('etape', '').strip()

    modeles_source = {
        'cours_bapteme': (Invite, CoursBapteme),
        'baptise': (CoursBapteme, Baptise),
        'discipolat': (Baptise, Discipolat),
    }
    if etape not in modeles_source:
        return JsonResponse({'trouve': False, 'message': "Étape inconnue."}, status=400)

    modele_source, modele_cible = modeles_source[etape]
    source, erreur = _promouvoir_invite(request, invite_id, modele_source, modele_cible)
    if erreur:
        return JsonResponse({'trouve': False, 'message': erreur})

    return JsonResponse({
        'trouve': True,
        'invite_id': source.pk,
        'data': {
            'nom_inv': source.nom_inv or '',
            'prenoms_inv': source.prenoms_inv or '',
            'sexe': source.sexe or '',
            'date_nais': source.date_nais.strftime('%d/%m/%Y') if source.date_nais else '',
            'age_inv': source.age_inv or '',
            'telephone_inv': source.telephone_inv or '',
            'categorie_inv': source.categorie_inv or '',
            'situation_matri': source.situation_matri or '',
            'profession_inv': source.profession_inv or '',
            'ville': source.ville or '',
            'commune_inv': source.commune_inv or '',
            'quartier_inv': source.quartier_inv or '',
        },
    })


#----------------------------------------------------------------------

# =====================================================================
#  Requêtes 1 à 5 : synthèse des invités d'une période et de leur
#  progression dans le parcours (cours de baptême / baptisé / discipolat /
#  membre).
# =====================================================================

def _periode_depuis_requete(request):
    date_debut_raw = request.GET.get('date_debut', '').strip()
    date_fin_raw = request.GET.get('date_fin', '').strip()
    date_debut = parse_date_fr(date_debut_raw) if date_debut_raw else None
    date_fin = parse_date_fr(date_fin_raw) if date_fin_raw else None
    return date_debut_raw, date_fin_raw, date_debut, date_fin


def _filtrer_periode(queryset, date_debut, date_fin):
    if date_debut:
        queryset = queryset.filter(date_programme__gte=date_debut)
    if date_fin:
        queryset = queryset.filter(date_programme__lte=date_fin)
    return queryset


def _sessions_de_la_periode(queryset, date_debut, date_fin):
    """Cours dont les dates chevauchent la période demandée, avec leurs inscrits.

    Performance : les inscrits (Baptise / CoursBapteme / Discipolat héritent de
    Invite, donc chaque lecture fait une jointure sur la table INVITES de ~40
    colonnes) sont chargés avec SEULEMENT les colonnes affichées par
    includes/synthese_sessions.html, au lieu de toutes les colonnes.
    """
    if date_debut:
        queryset = queryset.filter(date_fin__gte=date_debut)
    if date_fin:
        queryset = queryset.filter(date_debut__lte=date_fin)
    relation = queryset.model._meta.get_field('inscrits')
    inscrits = relation.related_model.objects.only(
        'nom_complet', 'date_nais', 'date_inscription', 'statut', relation.field.attname,
    ).order_by('nom_inv', 'prenoms_inv')
    return queryset.prefetch_related(Prefetch('inscrits', queryset=inscrits)).order_by('-date_debut', '-pk')


@login_required(login_url='connexion')
def rapport_pdf_invites_bapteme(request):
    """Requête 6 : rapport PDF pour une période sur le nombre total
    d'invités, le nombre de baptisés et le nombre d'invités inscrits au
    cours de baptême, avec statistiques basées sur le nombre d'invités."""
    date_debut_raw, date_fin_raw, date_debut, date_fin = _periode_depuis_requete(request)
    eglise = eglise_connectee(request)

    invites = _filtrer_periode(donnees_de_eglise(Invite.objects.all(), request), date_debut, date_fin)
    en_cours_bapteme = _filtrer_periode(donnees_de_eglise(CoursBapteme.objects.all(), request), date_debut, date_fin)
    baptises = _filtrer_periode(donnees_de_eglise(Baptise.objects.all(), request), date_debut, date_fin)
    en_discipolat = _filtrer_periode(donnees_de_eglise(Discipolat.objects.all(), request), date_debut, date_fin)
    devenus_membres = invites.filter(membre_issu__isnull=False)
    nb_cours_bapteme = _sessions_de_la_periode(donnees_de_eglise(SessionCoursBapteme.objects.all(), request), date_debut, date_fin).count()
    nb_cours_discipolat = _sessions_de_la_periode(donnees_de_eglise(SessionDiscipolat.objects.all(), request), date_debut, date_fin).count()

    total_invites = invites.count()

    def taux(effectif):
        return f"{(effectif / total_invites * 100):.1f} %" if total_invites else "0,0 %"

    fin_defaut = "aujourd'hui"
    periode_txt = f"Du {date_debut_raw or '...'} au {date_fin_raw or fin_defaut}"
    sous_titre = f"{eglise.nom_eglise if eglise else 'Toutes les églises'} — {periode_txt}"

    resume = [
        ("Nombre total d'invités", total_invites),
        ("Cours de baptême organisés sur la période", nb_cours_bapteme),
        ("Invités inscrits au cours de baptême", f"{en_cours_bapteme.count()} ({taux(en_cours_bapteme.count())})"),
        ("Invités baptisés", f"{baptises.count()} ({taux(baptises.count())})"),
        ("Cours de discipolat organisés sur la période", nb_cours_discipolat),
        ("Invités inscrits en discipolat", f"{en_discipolat.count()} ({taux(en_discipolat.count())})"),
        ("Invités devenus membres", f"{devenus_membres.count()} ({taux(devenus_membres.count())})"),
    ]

    entetes = ["Nom & prénoms", "Sexe", "Téléphone", "Date programme", "Cours baptême", "Baptisé", "Discipolat", "Membre"]
    # Une seule requête par étape (au lieu de 4 requêtes par invité).
    ids_cours = set(en_cours_bapteme.values_list('pk', flat=True))
    ids_baptises = set(baptises.values_list('pk', flat=True))
    ids_discipolat = set(en_discipolat.values_list('pk', flat=True))
    ids_membres = set(devenus_membres.values_list('pk', flat=True))
    oui_non = lambda condition: 'Oui' if condition else 'Non'
    lignes = []
    for inv in invites.order_by('nom_inv'):
        lignes.append([
            inv.nom_complet, inv.sexe, inv.telephone_inv,
            inv.date_programme.strftime('%d/%m/%Y') if inv.date_programme else '-',
            oui_non(inv.pk in ids_cours), oui_non(inv.pk in ids_baptises),
            oui_non(inv.pk in ids_discipolat), oui_non(inv.pk in ids_membres),
        ])

    return generer_pdf_tableau(
        titre="Rapport des invités et du parcours de baptême",
        sous_titre=sous_titre,
        resume=resume,
        entetes=entetes,
        lignes=lignes,
        filename="rapport_invites_bapteme.pdf",
    )


# =====================================================================
#  MODULE FINANCE
# =====================================================================

def _periode_finance_par_defaut(request):
    """Même résultat que `_periode_depuis_requete`, sauf au premier affichage
    (aucun paramètre de période dans l'URL) : la période prend alors par défaut
    du 01/01 de l'année en cours à la date du jour. Si l'utilisateur valide le
    filtre avec des champs vides, ses valeurs sont respectées (pas de défaut).
    """
    if 'date_debut' in request.GET or 'date_fin' in request.GET:
        return _periode_depuis_requete(request)
    aujourdhui = timezone.localdate()
    debut = aujourdhui.replace(month=1, day=1)
    return debut.strftime('%d/%m/%Y'), aujourdhui.strftime('%d/%m/%Y'), debut, aujourdhui


def _filtrer_tresorerie(request):
    """Filtres COMMUNS à la liste, à l'état imprimable et à l'export Excel de la
    trésorerie : recherche (libellé, type d'entrée, type de sortie), types, période
    (par défaut du 01/01 de l'année en cours à aujourd'hui).

    Retourne (visibles, mouvements, report, p) :
      visibles   : tous les mouvements que l'utilisateur a le droit de voir ;
      mouvements : ceux qui respectent les filtres (période comprise) ;
      report     : solde reporté = solde des mouvements (mêmes filtres de recherche /
                   type) antérieurs à la date de début ; 0 si pas de date de début ;
      p          : valeurs des filtres pour réafficher les formulaires.
    Le solde progressif d'une ligne = report + cumul des mouvements jusqu'à elle
    (ordre chronologique : date puis numéro)."""
    visibles = mouvements_finance_visibles(request)
    search = request.GET.get('search', '').strip()
    type_entree_id = request.GET.get('type_entree', '').strip()
    type_sortie_id = request.GET.get('type_sortie', '').strip()
    date_debut_raw, date_fin_raw, date_debut, date_fin = _periode_finance_par_defaut(request)

    base = visibles
    if search:
        base = base.filter(
            Q(libelle__icontains=search)
            | Q(type_entree__libelle__icontains=search)
            | Q(type_sortie__libelle__icontains=search)
        )
    if type_entree_id.isdigit():
        base = base.filter(type_entree_id=type_entree_id)
    if type_sortie_id.isdigit():
        base = base.filter(type_sortie_id=type_sortie_id)

    mouvements = base
    if date_debut:
        mouvements = mouvements.filter(date__gte=date_debut)
    if date_fin:
        mouvements = mouvements.filter(date__lte=date_fin)

    report = 0
    if date_debut:
        ag = base.filter(date__lt=date_debut).aggregate(e=Sum('entree'), d=Sum('depense'))
        report = (ag['e'] or 0) - (ag['d'] or 0)

    p = {
        'search': search, 'type_entree_id': type_entree_id, 'type_sortie_id': type_sortie_id,
        'date_debut': date_debut_raw, 'date_fin': date_fin_raw,
    }
    return visibles, mouvements, report, p


def _filtres_tresorerie_txt(p):
    """Lignes de rappel des filtres (états imprimés, feuille Excel)."""
    txt = [f"Période : du {p['date_debut'] or '…'} au {p['date_fin'] or '…'}"]
    if p['type_entree_id'].isdigit():
        t = TypeEntree.objects.filter(pk=p['type_entree_id']).first()
        if t:
            txt.append(f"Type d'entrée : {t.libelle}")
    if p['type_sortie_id'].isdigit():
        t = TypeSortie.objects.filter(pk=p['type_sortie_id']).first()
        if t:
            txt.append(f"Type de sortie : {t.libelle}")
    if p['search']:
        txt.append(f"Recherche : {p['search']}")
    return txt


def _lignes_tresorerie(mouvements, report):
    """Mouvements en ordre chronologique avec le solde progressif (report inclus)."""
    lignes, cumul = [], report
    for m in mouvements.order_by('date', 'pk'):
        cumul += (m.entree or 0) - (m.depense or 0)
        lignes.append({'m': m, 'cumul': cumul})
    return lignes


@login_required(login_url='connexion')
@finance_access_required
def tresorerie_list(request):
    visibles, mouvements, report, p = _filtrer_tresorerie(request)

    # Solde global fixe : cumul de TOUS les mouvements visibles, sur toute la
    # période (ni filtre de dates, ni filtre de type, ni limite à l'année en cours).
    agg_global = visibles.aggregate(total_entrees=Sum('entree'), total_depenses=Sum('depense'))
    solde_global_fixe = (agg_global['total_entrees'] or 0) - (agg_global['total_depenses'] or 0)

    agg = mouvements.aggregate(total_entrees=Sum('entree'), total_depenses=Sum('depense'))
    total_entrees = agg['total_entrees'] or 0
    total_depenses = agg['total_depenses'] or 0

    # Solde progressif calculé par la base (fonction de fenêtre) : il reste juste
    # quelle que soit la page affichée. La liste garde l'ordre « plus récent d'abord ».
    progressif = Window(
        expression=Sum(F('entree') - F('depense')),
        order_by=[F('date').asc(), F('pk').asc()],
    ) + Value(Decimal(report), output_field=DecimalField(max_digits=16, decimal_places=2))
    liste = mouvements.annotate(solde_progressif=progressif).order_by('-date', '-pk')

    return render(request, 'tresorerie_list.html', {
        'mouvements': paginer(request, liste),
        'report': report,
        'total_entrees': total_entrees,
        'total_depenses': total_depenses,
        'solde': total_entrees - total_depenses,
        'solde_global_fixe': solde_global_fixe,
        'types_entree': TypeEntree.objects.filter(actif=True),
        'types_sortie': TypeSortie.objects.filter(actif=True),
        'search': p['search'],
        'type_entree_id': p['type_entree_id'],
        'type_sortie_id': p['type_sortie_id'],
        'date_debut': p['date_debut'], 'date_fin': p['date_fin'],
        'query_string': request.GET.urlencode(),
        # Modifier / supprimer : Admin église (et superutilisateur) uniquement.
        'peut_saisir': is_admin_eglise(request) or request.user.is_superuser,
        # Créer un mouvement : Admin église et Utilisateur financier de l'église.
        'peut_creer': bool(
            request.user.is_superuser
            or (getattr(request.user, 'profil', None) and request.user.profil.role in ROLES_FINANCE_EGLISE)
        ),
        'admin_financier': is_admin_financier(request),
    })


@login_required(login_url='connexion')
@finance_access_required
def tresorerie_etat(request):
    """État imprimable de la trésorerie sur une période donnée.

    Mêmes filtres que la liste. Calculs : total entrées, total dépenses, solde de
    la période, report des périodes précédentes, solde à la fin de la période et
    solde global fixe (cumul de tous les mouvements visibles, toutes périodes)."""
    visibles, mouvements, report, p = _filtrer_tresorerie(request)

    agg_global = visibles.aggregate(e=Sum('entree'), d=Sum('depense'))
    solde_global = (agg_global['e'] or 0) - (agg_global['d'] or 0)

    lignes = _lignes_tresorerie(mouvements, report)
    total_entrees = sum((l['m'].entree or 0) for l in lignes)
    total_depenses = sum((l['m'].depense or 0) for l in lignes)

    def _recap(champ_type, champ_montant):
        qs = (mouvements.order_by().filter(**{f'{champ_montant}__gt': 0})
              .values(f'{champ_type}__libelle')
              .annotate(total=Sum(champ_montant), nb=Count('pk'))
              .order_by('-total'))
        return [{'libelle': r[f'{champ_type}__libelle'] or 'Sans type', 'total': r['total'], 'nb': r['nb']}
                for r in qs]

    return render(request, 'tresorerie_etat.html', {
        'lignes': lignes,
        'nb_mouvements': len(lignes),
        'report': report,
        'total_entrees': total_entrees,
        'total_depenses': total_depenses,
        'solde': total_entrees - total_depenses,
        'solde_fin': report + total_entrees - total_depenses,
        'solde_global': solde_global,
        'recap_entrees': _recap('type_entree', 'entree'),
        'recap_depenses': _recap('type_sortie', 'depense'),
        'filtres_txt': _filtres_tresorerie_txt(p),
        'date_debut': p['date_debut'], 'date_fin': p['date_fin'],
        'type_entree_id': p['type_entree_id'], 'type_sortie_id': p['type_sortie_id'],
        'search': p['search'],
        'numero_etat': "TRE-" + timezone.localdate().strftime('%Y%m%d'),
        'admin_financier': is_admin_financier(request),
        'query_string': request.GET.urlencode(),
        'edite_le': timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
        'edite_par': request.user.get_full_name() or request.user.get_username(),
    })


@login_required(login_url='connexion')
@finance_access_required
def tresorerie_export_excel(request):
    """Export Excel de la trésorerie sur la période définie (mêmes filtres que la
    liste) : détail avec solde progressif, totaux, solde global et récapitulatif."""
    from io import BytesIO
    from django.http import HttpResponse
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    visibles, mouvements, report, p = _filtrer_tresorerie(request)
    agg_global = visibles.aggregate(e=Sum('entree'), d=Sum('depense'))
    solde_global = (agg_global['e'] or 0) - (agg_global['d'] or 0)
    lignes = _lignes_tresorerie(mouvements.select_related('eglise', 'type_entree', 'type_sortie'), report)
    admin_fin = is_admin_financier(request)

    classeur = Workbook()
    f = classeur.active
    f.title = 'Trésorerie'
    f.append([_cellule_sure('ÉTAT DE LA TRÉSORERIE')]); f['A1'].font = Font(bold=True, size=14)
    for t in _filtres_tresorerie_txt(p):
        f.append([_cellule_sure(t)])
    f.append([f"Exporté le {timezone.localtime().strftime('%d/%m/%Y à %H:%M')} par {request.user.get_username()}"])
    f.append([])

    entetes = ['N°', 'Date'] + (['Église'] if admin_fin else []) + [
        "Type d'entrée", 'Type de sortie', 'Libellé', 'Entrée', 'Dépense', 'Solde progressif']
    ligne_entete = f.max_row + 1
    f.append(entetes)
    for c in f[ligne_entete]:
        c.font = Font(bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='013947')
        c.alignment = Alignment(vertical='center', horizontal='center', wrap_text=True)

    fmt = '#,##0;[Red]-#,##0'
    if report:
        r = [None, None] + ([None] if admin_fin else []) + [None, None, 'Report des périodes précédentes', None, None, float(report)]
        f.append(r)
        for c in f[f.max_row]:
            c.font = Font(italic=True)
    premiere = f.max_row + 1
    for l in lignes:
        m = l['m']
        f.append([m.pk, m.date] + ([_cellule_sure(m.eglise.nom_eglise)] if admin_fin else []) + [
            _cellule_sure(m.type_entree.libelle if m.type_entree_id else ''),
            _cellule_sure(m.type_sortie.libelle if m.type_sortie_id else ''),
            _cellule_sure(m.libelle),
            float(m.entree or 0), float(m.depense or 0), float(l['cumul'])])
        f.cell(row=f.max_row, column=2).number_format = 'DD/MM/YYYY'
    derniere = f.max_row
    col_e = 2 + (1 if admin_fin else 0) + 4               # colonne « Entrée »
    col_d, col_s = col_e + 1, col_e + 2
    L = get_column_letter

    total_e = sum((l['m'].entree or 0) for l in lignes)
    total_d = sum((l['m'].depense or 0) for l in lignes)

    def ligne_total(libelle, e=None, d=None, s=None, gras=True):
        row = [None] * len(entetes)
        row[col_e - 2] = libelle
        if e is not None: row[col_e - 1] = e
        if d is not None: row[col_d - 1] = d
        if s is not None: row[col_s - 1] = s
        f.append(row)
        for c in f[f.max_row]:
            c.font = Font(bold=gras)
            c.fill = PatternFill('solid', fgColor='E8EEF1')
    f.append([])
    # Totaux écrits en formules : ils suivent les modifications faites dans Excel.
    # (la ligne vide ci-dessus ne compte pas dans max_row : la ligne de total est derniere + 2)
    r_tot = derniere + 2
    if lignes:
        ligne_total('TOTAL DE LA PÉRIODE',
                    e=f'=SUM({L(col_e)}{premiere}:{L(col_e)}{derniere})',
                    d=f'=SUM({L(col_d)}{premiere}:{L(col_d)}{derniere})',
                    s=f'={L(col_e)}{r_tot}-{L(col_d)}{r_tot}')
    else:
        ligne_total('TOTAL DE LA PÉRIODE', e=0, d=0, s=0)
    ligne_total('SOLDE À LA FIN DE LA PÉRIODE (report inclus)', s=float(report + total_e - total_d))
    ligne_total('SOLDE GLOBAL (toutes périodes)', s=float(solde_global))

    for row in f.iter_rows(min_row=ligne_entete + 1, min_col=col_e, max_col=col_s):
        for c in row:
            c.number_format = fmt
    largeurs = {1: 7, 2: 12}
    for i in range(1, len(entetes) + 1):
        f.column_dimensions[L(i)].width = largeurs.get(i, 18)
    f.column_dimensions[L(col_e - 1)].width = 48        # libellé
    f.freeze_panes = f.cell(row=ligne_entete + 1, column=1)

    # Feuille 2 : récapitulatif par type
    g = classeur.create_sheet('Récapitulatif par type')
    g.append(['Entrées par type']); g['A1'].font = Font(bold=True, size=13)
    g.append(["Type d'entrée", 'Nombre', 'Montant'])
    for c in g[2]:
        c.font = Font(bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='013947')
    for r in (mouvements.order_by().filter(entree__gt=0).values('type_entree__libelle')
              .annotate(t=Sum('entree'), n=Count('pk')).order_by('-t')):
        g.append([_cellule_sure(r['type_entree__libelle'] or 'Sans type'), r['n'], float(r['t'])])
    g.append(['TOTAL', None, float(total_e)]); g[g.max_row][0].font = Font(bold=True)
    g.append([]); g.append(['Dépenses par type']); g[g.max_row][0].font = Font(bold=True, size=13)
    g.append(['Type de sortie', 'Nombre', 'Montant'])
    for c in g[g.max_row]:
        c.font = Font(bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='013947')
    for r in (mouvements.order_by().filter(depense__gt=0).values('type_sortie__libelle')
              .annotate(t=Sum('depense'), n=Count('pk')).order_by('-t')):
        g.append([_cellule_sure(r['type_sortie__libelle'] or 'Sans type'), r['n'], float(r['t'])])
    g.append(['TOTAL', None, float(total_d)]); g[g.max_row][0].font = Font(bold=True)
    for row in g.iter_rows(min_col=3, max_col=3):
        for c in row: c.number_format = fmt
    g.column_dimensions['A'].width = 40; g.column_dimensions['B'].width = 10; g.column_dimensions['C'].width = 18

    tampon = BytesIO(); classeur.save(tampon)
    rep = HttpResponse(tampon.getvalue(),
                       content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    rep['Content-Disposition'] = f'attachment; filename="tresorerie_{timezone.localdate():%Y%m%d}.xlsx"'
    return rep


def _montant_renseigne(request, prefixe, champ):
    """True si le montant de la colonne (`debit`/`credit`) est saisi et non nul."""
    brut = re.sub(r'\s+', '', request.POST.get(f'{prefixe}-{champ}') or '').replace(',', '.')
    if not brut:
        return False
    try:
        return float(brut) != 0
    except ValueError:
        return True  # valeur invalide : la validation du formulaire affichera l'erreur


def _formulaires_tresorerie(request, mouvement=None):
    """Construit les deux colonnes Débit / Crédit.

    Une seule colonne peut être renseignée à la fois. Retourne
    (form_debit, form_credit, valide, form_actif)."""
    if request.method != 'POST':
        debit = TresorerieForm(prefix='debit', sens='debit',
                               instance=mouvement if mouvement and mouvement.entree > 0 else None)
        credit = TresorerieForm(prefix='credit', sens='credit',
                                instance=mouvement if mouvement and mouvement.entree <= 0 else None)
        return debit, credit, False, None

    a_debit = _montant_renseigne(request, 'debit', 'entree')
    a_credit = _montant_renseigne(request, 'credit', 'depense')
    debit = TresorerieForm(prefix='debit', sens='debit')
    credit = TresorerieForm(prefix='credit', sens='credit')
    if a_debit and a_credit:
        messages.error(request, "Renseignez une seule colonne à la fois : Débit ou Crédit.")
        debit = TresorerieForm(request.POST, request.FILES, prefix='debit', sens='debit')
        credit = TresorerieForm(request.POST, request.FILES, prefix='credit', sens='credit')
        return debit, credit, False, None
    if a_credit:
        credit = TresorerieForm(request.POST, request.FILES, prefix='credit', sens='credit',
                                instance=mouvement)
        return debit, credit, credit.is_valid(), credit
    # Débit renseigné, ou aucune colonne : on valide le débit (erreur « montant requis »)
    debit = TresorerieForm(request.POST, request.FILES, prefix='debit', sens='debit',
                           instance=mouvement)
    if not a_debit:
        messages.error(request, "Renseignez le montant dans la colonne Débit (entrée) ou Crédit (dépense).")
    return debit, credit, debit.is_valid(), debit


@login_required(login_url='connexion')
@droit_requis('creer', '/finance/')
def tresorerie_create(request):
    if eglise_connectee(request) is None:
        # Un superutilisateur n'est rattaché à aucune église : sans ce garde-fou,
        # l'enregistrement échouait (église obligatoire sur chaque mouvement).
        messages.error(request, "Connectez-vous avec un compte Financier pour saisir un mouvement.")
        return redirect('tresorerie_list')
    form_debit, form_credit, valide, form_actif = _formulaires_tresorerie(request)
    if valide:
        mouvement = form_actif.save(commit=False)
        mouvement.eglise = eglise_connectee(request)
        tracer_auteur(request, mouvement, creation=True)
        mouvement.save()
        messages.success(request, "Mouvement de trésorerie enregistré avec succès.")
        return redirect('tresorerie_list')
    return render(request, 'tresorerie_form.html', {
        'form_debit': form_debit, 'form_credit': form_credit,
        'title': 'Nouveau mouvement de trésorerie',
        'type_entree_form': TypeEntreeForm(),
        'type_sortie_form': TypeSortieForm(),
        'peut_creer_type': peut_creer_type_finance(request),
        'peut_gerer_types': is_admin_eglise(request) or request.user.is_superuser,
    })


def _mouvement_a_modifier_ou_404(request, pk):
    """Mouvement de trésorerie que le compte connecté a le droit de modifier
    ou de supprimer.

    - Superutilisateur : tous les mouvements, de toutes les églises (il les voit
      dans la liste, il doit donc pouvoir les modifier). Avant, le filtre
      `eglise=None` ne correspondait à aucune ligne et donnait une page 404.
    - Admin église : uniquement les mouvements de sa propre église.
    """
    if request.user.is_superuser:
        return get_object_or_404(Tresorerie, pk=pk)
    return get_object_or_404(Tresorerie, pk=pk, eglise=eglise_connectee(request))


@login_required(login_url='connexion')
@droit_requis('modifier', '/finance/')
def tresorerie_update(request, pk):
    mouvement = _mouvement_a_modifier_ou_404(request, pk)
    if mouvement.est_versement_engagement:
        messages.error(
            request,
            "Ce mouvement provient du versement d'un engagement : modifiez ou supprimez "
            "le versement depuis la page de l'engagement.")
        return redirect('engagement_detail', pk=mouvement.versement_engagement.engagement_id)
    if mouvement.est_reservation_salle:
        messages.error(
            request,
            "Ce mouvement provient de la validation d'une réservation de salle : il ne se modifie "
            "ni ne se supprime depuis la trésorerie (la demande validée est figée).")
        return redirect('reservation_salle_detail', pk=mouvement.reservation_salle.pk)
    form_debit, form_credit, valide, form_actif = _formulaires_tresorerie(request, mouvement)
    if valide:
        mouvement_modifie = form_actif.save(commit=False)
        tracer_auteur(request, mouvement_modifie, creation=False)
        mouvement_modifie.save()
        messages.success(request, "Mouvement mis à jour avec succès.")
        return redirect('tresorerie_list')
    return render(request, 'tresorerie_form.html', {
        'form_debit': form_debit, 'form_credit': form_credit,
        'title': 'Modifier le mouvement', 'mouvement': mouvement,
        'type_entree_form': TypeEntreeForm(),
        'type_sortie_form': TypeSortieForm(),
        'peut_creer_type': True,
        'peut_gerer_types': True,
    })


@login_required(login_url='connexion')
@droit_requis('supprimer', '/finance/')
def tresorerie_delete(request, pk):
    mouvement = _mouvement_a_modifier_ou_404(request, pk)
    if mouvement.est_versement_engagement:
        messages.error(
            request,
            "Ce mouvement provient du versement d'un engagement : modifiez ou supprimez "
            "le versement depuis la page de l'engagement.")
        return redirect('engagement_detail', pk=mouvement.versement_engagement.engagement_id)
    if mouvement.est_reservation_salle:
        messages.error(
            request,
            "Ce mouvement provient de la validation d'une réservation de salle : il ne se modifie "
            "ni ne se supprime depuis la trésorerie (la demande validée est figée).")
        return redirect('reservation_salle_detail', pk=mouvement.reservation_salle.pk)
    if request.method == 'POST':
        mouvement.delete()
        messages.success(request, "Mouvement supprimé avec succès.")
        return redirect('tresorerie_list')
    return render(request, 'tresorerie_confirm_delete.html', {'mouvement': mouvement})


@login_required(login_url='connexion')
@droit_requis('creer', '/finance/types-entree/')
def type_transaction_create(request):
    """Permet à l'Admin église de créer à la volée un nouveau type d'ENTRÉE
    (quête, offrande, ... ou tout autre libellé)."""
    if request.method == 'POST':
        form = TypeEntreeForm(request.POST)
        if form.is_valid():
            type_entree = form.save()
            messages.success(request, f"Type d'entrée « {type_entree.libelle} » créé avec succès.")
        else:
            messages.error(request, "Impossible de créer ce type : " + "; ".join(
                f"{champ} : {', '.join(erreurs)}" for champ, erreurs in form.errors.items()
            ))
    return redirect(request.META.get('HTTP_REFERER', reverse('tresorerie_list')))


@login_required(login_url='connexion')
@droit_requis('creer', '/finance/types-sortie/')
def type_sortie_create(request):
    """Permet à l'Admin église de créer à la volée un nouveau type de SORTIE
    (charge fixe, entretien, ... ou tout autre libellé)."""
    if request.method == 'POST':
        form = TypeSortieForm(request.POST)
        if form.is_valid():
            type_sortie = form.save()
            messages.success(request, f"Type de sortie « {type_sortie.libelle} » créé avec succès.")
        else:
            messages.error(request, "Impossible de créer ce type : " + "; ".join(
                f"{champ} : {', '.join(erreurs)}" for champ, erreurs in form.errors.items()
            ))
    return redirect(request.META.get('HTTP_REFERER', reverse('tresorerie_list')))


def _contexte_finance_globale(request):
    """Cumul des finances de toutes les églises (Admin-financier et
    superutilisateur) : tableau regroupé par église, filtrable par église et
    par période, imprimable (états financiers pour les rapports)."""
    from urllib.parse import urlencode

    date_debut_raw, date_fin_raw, date_debut, date_fin = _periode_finance_par_defaut(request)
    eglise_fixe = None
    if is_admin_financier(request):
        eglise_ids = _eglise_ids_filtrees(request)
    else:
        # Admin église / Utilisateur : le cumul porte sur l'église active.
        eglise_fixe = eglise_connectee(request)
        eglise_ids = [eglise_fixe.pk]

    mouvements = mouvements_finance_visibles(request)

    # Solde global fixe : toutes les églises, toute la période, sans aucun filtre.
    agg_global = mouvements.aggregate(total_entrees=Sum('entree'), total_depenses=Sum('depense'))
    solde_global_fixe = (agg_global['total_entrees'] or 0) - (agg_global['total_depenses'] or 0)

    if date_debut:
        mouvements = mouvements.filter(date__gte=date_debut)
    if date_fin:
        mouvements = mouvements.filter(date__lte=date_fin)
    if eglise_ids:
        mouvements = mouvements.filter(eglise_id__in=eglise_ids)

    par_eglise = (
        mouvements.values('eglise__idfeglise', 'eglise__nom_eglise')
        .annotate(total_entrees=Sum('entree'), total_depenses=Sum('depense'))
        .order_by('eglise__nom_eglise')
    )
    par_eglise = [
        {
            **ligne,
            'solde': (ligne['total_entrees'] or 0) - (ligne['total_depenses'] or 0),
        }
        for ligne in par_eglise
    ]

    # Entrées regroupées par TypeEntree, sorties regroupées par TypeSortie.
    par_type = [
        {
            **ligne,
            'type_libelle': ligne['type_entree__libelle'] or ligne['type_sortie__libelle'] or '',
            'genre': 'Entrée' if ligne['type_entree__libelle'] else ('Sortie' if ligne['type_sortie__libelle'] else ''),
            'solde': (ligne['total_entrees'] or 0) - (ligne['total_depenses'] or 0),
        }
        for ligne in (
            mouvements.values('type_entree__libelle', 'type_sortie__libelle')
            .annotate(total_entrees=Sum('entree'), total_depenses=Sum('depense'))
            .order_by('type_sortie__libelle', 'type_entree__libelle')
        )
    ]
    par_type.sort(key=lambda l: (l['genre'] != 'Entrée', l['type_libelle'].lower()))

    cumul = mouvements.aggregate(total_entrees=Sum('entree'), total_depenses=Sum('depense'))
    cumul_entrees = cumul['total_entrees'] or 0
    cumul_depenses = cumul['total_depenses'] or 0

    # Paramètres du filtre courant, réutilisés par les liens « Rapport PDF ».
    params = []
    if date_debut_raw:
        params.append(('date_debut', date_debut_raw))
    if date_fin_raw:
        params.append(('date_fin', date_fin_raw))
    params += [('eglise', pk) for pk in eglise_ids]

    return {
        'date_debut': date_debut_raw, 'date_fin': date_fin_raw,
        'eglises': Eglise.objects.order_by('nom_eglise'),
        'eglise_fixe': eglise_fixe,
        'eglise_ids': eglise_ids,
        'eglises_choisies': list(Eglise.objects.filter(pk__in=eglise_ids).order_by('nom_eglise').values_list('nom_eglise', flat=True)),
        'par_eglise': par_eglise,
        'par_type': par_type,
        'cumul_entrees': cumul_entrees,
        'cumul_depenses': cumul_depenses,
        'cumul_solde': cumul_entrees - cumul_depenses,
        'solde_global_fixe': solde_global_fixe,
        'filtre_qs': urlencode(params),
        'aujourdhui': timezone.localdate(),
    }


@login_required(login_url='connexion')
@finance_cumul_required
def finance_globale(request):
    return render(request, 'finance_globale.html', _contexte_finance_globale(request))


@login_required(login_url='connexion')
@finance_cumul_required
def finance_globale_etat(request):
    """État imprimable du cumul des finances (par église et par type) sur la période
    choisie : total entrées, total dépenses, solde de la période et solde global fixe."""
    ctx = _contexte_finance_globale(request)
    ctx.update({
        'numero_etat': "CUM-" + timezone.localdate().strftime('%Y%m%d'),
        'edite_le': timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
        'edite_par': request.user.get_full_name() or request.user.get_username(),
    })
    return render(request, 'finance_globale_etat.html', ctx)


@login_required(login_url='connexion')
@finance_access_required
def rapport_pdf_finances_eglises(request):
    """Requête 7 : rapport PDF des finances (cumul) sur une période.

    Le rapport porte UNIQUEMENT sur l'église à laquelle le compte connecté est
    rattaché, quel que soit son rôle et quels que soient les paramètres de
    l'adresse (?eglise=... est ignoré). Seul un compte sans église (ex. un
    superutilisateur non rattaché) garde la vue sur toutes les églises."""
    date_debut_raw, date_fin_raw, date_debut, date_fin = _periode_depuis_requete(request)

    mouvements = mouvements_finance_visibles(request)
    if date_debut:
        mouvements = mouvements.filter(date__gte=date_debut)
    if date_fin:
        mouvements = mouvements.filter(date__lte=date_fin)
    eglise_connectee_obj = eglise_de_saisie(request)
    if eglise_connectee_obj:
        eglise_ids = [eglise_connectee_obj.pk]
    else:
        eglise_ids = _eglise_ids_filtrees(request)
    if eglise_ids:
        mouvements = mouvements.filter(eglise_id__in=eglise_ids)

    par_eglise = (
        mouvements.values('eglise__nom_eglise')
        .annotate(total_entrees=Sum('entree'), total_depenses=Sum('depense'))
        .order_by('eglise__nom_eglise')
    )

    entetes = ["Église", "Total entrées (FCFA)", "Total dépenses (FCFA)", "Solde (FCFA)"]
    lignes = []
    cumul_entrees = cumul_depenses = 0
    for ligne in par_eglise:
        entrees = ligne['total_entrees'] or 0
        depenses = ligne['total_depenses'] or 0
        cumul_entrees += entrees
        cumul_depenses += depenses
        lignes.append([
            ligne['eglise__nom_eglise'] or 'Église non renseignée',
            f"{entrees:,.0f}".replace(',', ' '),
            f"{depenses:,.0f}".replace(',', ' '),
            f"{entrees - depenses:,.0f}".replace(',', ' '),
        ])

    fin_defaut = "aujourd'hui"
    periode_txt = f"Du {date_debut_raw or '...'} au {date_fin_raw or fin_defaut}"
    if eglise_ids:
        noms = list(Eglise.objects.filter(pk__in=eglise_ids).order_by('nom_eglise').values_list('nom_eglise', flat=True))
        periode_txt += " — " + ", ".join(noms)
    libelle_total = "Total église" if eglise_connectee_obj else "Total général"
    resume = [
        (f"{libelle_total} — Entrées", f"{cumul_entrees:,.0f} FCFA".replace(',', ' ')),
        (f"{libelle_total} — Dépenses", f"{cumul_depenses:,.0f} FCFA".replace(',', ' ')),
        (f"{libelle_total} — Solde", f"{cumul_entrees - cumul_depenses:,.0f} FCFA".replace(',', ' ')),
    ]

    return generer_pdf_tableau(
        titre="Rapport financier de l'église" if eglise_connectee_obj else "Rapport financier par église",
        sous_titre=periode_txt,
        resume=resume,
        entetes=entetes,
        lignes=lignes,
        filename="rapport_finances_eglises.pdf",
    )


@login_required(login_url='connexion')
@finance_access_required
def rapport_pdf_finances_types(request):
    """Requête 8 : rapport PDF sur les finances par type, ou par entrée,
    ou par dépense, par église."""
    date_debut_raw, date_fin_raw, date_debut, date_fin = _periode_depuis_requete(request)
    mode = request.GET.get('mode', 'type')  # 'type' | 'entree' | 'depense'
    # Le rapport porte UNIQUEMENT sur l'église du compte connecté (?eglise=
    # est ignoré). Seul un compte sans église garde le choix / toutes les églises.
    eglise_connectee_obj = eglise_de_saisie(request)
    if eglise_connectee_obj:
        eglise_id = str(eglise_connectee_obj.pk)
    else:
        eglise_id = request.GET.get('eglise', '').strip()
        if not eglise_id.isdigit():
            eglise_id = ''

    mouvements = mouvements_finance_visibles(request)
    if date_debut:
        mouvements = mouvements.filter(date__gte=date_debut)
    if date_fin:
        mouvements = mouvements.filter(date__lte=date_fin)
    if eglise_id:
        mouvements = mouvements.filter(eglise_id=eglise_id)

    if mode == 'entree':
        mouvements = mouvements.filter(entree__gt=0)
        titre = "Rapport financier — Entrées par type"
    elif mode == 'depense':
        mouvements = mouvements.filter(depense__gt=0)
        titre = "Rapport financier — Dépenses par type"
    else:
        titre = "Rapport financier par type de mouvement"

    par_type = sorted(
        (
            {**l, 'type_libelle': l['type_entree__libelle'] or l['type_sortie__libelle'] or '—',
             'entree_type': bool(l['type_entree__libelle'])}
            for l in mouvements.values('type_entree__libelle', 'type_sortie__libelle')
            .annotate(total_entrees=Sum('entree'), total_depenses=Sum('depense'))
        ),
        key=lambda l: (not l['entree_type'], l['type_libelle'].lower()),
    )

    entetes = ["Type (entrée / sortie)", "Entrées (FCFA)", "Dépenses (FCFA)", "Solde (FCFA)"]
    lignes = []
    cumul_entrees = cumul_depenses = 0
    for ligne in par_type:
        entrees = ligne['total_entrees'] or 0
        depenses = ligne['total_depenses'] or 0
        cumul_entrees += entrees
        cumul_depenses += depenses
        lignes.append([
            ("Entrée : " if ligne['entree_type'] else "Sortie : ") + ligne['type_libelle'],
            f"{entrees:,.0f}".replace(',', ' '),
            f"{depenses:,.0f}".replace(',', ' '),
            f"{entrees - depenses:,.0f}".replace(',', ' '),
        ])

    eglise_txt = "Toutes les églises"
    if eglise_connectee_obj:
        eglise_txt = eglise_connectee_obj.nom_eglise
    elif eglise_id:
        eglise_obj = Eglise.objects.filter(pk=eglise_id).first()
        eglise_txt = eglise_obj.nom_eglise if eglise_obj else eglise_txt

    fin_defaut = "aujourd'hui"
    periode_txt = f"Du {date_debut_raw or '...'} au {date_fin_raw or fin_defaut} — {eglise_txt}"
    resume = [
        ("Total — Entrées", f"{cumul_entrees:,.0f} FCFA".replace(',', ' ')),
        ("Total — Dépenses", f"{cumul_depenses:,.0f} FCFA".replace(',', ' ')),
        ("Total — Solde", f"{cumul_entrees - cumul_depenses:,.0f} FCFA".replace(',', ' ')),
    ]

    return generer_pdf_tableau(
        titre=titre, sous_titre=periode_txt, resume=resume,
        entetes=entetes, lignes=lignes, filename="rapport_finances_types.pdf",
    )


_vues_reservees_a_centrale = {
    'champs_mission': (
        'champs_mission_list', 'champs_mission_detail',
        'champs_mission_create', 'champs_mission_update',
        'champs_mission_delete',
    ),
    'ministères et départements': (
        'ministere_departement_list', 'ministere_departement_detail',
        'ministere_departement_create', 'ministere_departement_update',
        'ministere_departement_delete',
    ),
}

_vues_eglise_ou_centrale = {
    'décès': (
        'deces_list', 'deces_detail', 'deces_create',
        'deces_update', 'deces_delete',
    ),
    'affectations': (
        'affectation_list', 'affectation_detail', 'affectation_create',
        'affectation_update', 'affectation_delete', 'ajax_pasteur_affecte',
        'chronologie_historique_create',
        'rapport_parcours_missionnaire', 'rapport_chronopastoral_eglise',
    ),
    'tableau de bord': (
        'dashboard_graphique_sexe',
    ),
    'chronos pastoraux': (
        'chrono_pastoral_list', 'chrono_pastoral_detail',
        'chrono_pastoral_create', 'chrono_pastoral_update',
        'chrono_pastoral_delete',
    ),
    'parcours missionnaires': (
        'parcours_missionnaire_list', 'parcours_missionnaire_detail',
        'parcours_missionnaire_create', 'parcours_missionnaire_update',
        'parcours_missionnaire_delete',
    ),
    'enfants adoptifs': (
        'enfant_adoptif_list', 'enfant_adoptif_detail',
        'enfant_adoptif_create', 'enfant_adoptif_update',
        'enfant_adoptif_delete',
    ),
    'disciplines': (
        'discipline_list', 'discipline_detail', 'discipline_create',
        'discipline_update', 'discipline_delete',
    ),
    'responsables du champ': (
        'responsable_du_champ_list', 'responsable_du_champ_detail',
        'responsable_du_champ_create', 'responsable_du_champ_update',
        'responsable_du_champ_delete',
    ),
    'naissances': (
        'naissance_list', 'naissance_detail', 'naissance_create',
        'naissance_update', 'naissance_delete',
    ),
    'mariages': (
        'mariage_list', 'mariage_detail', 'mariage_create',
        'mariage_update', 'mariage_delete',
    ),
    'enfants protégés': (
        'enfant_protege_list', 'enfant_protege_detail',
        'enfant_protege_create', 'enfant_protege_update',
        'enfant_protege_delete',
    ),
    'enfants légitimes': (
        'enfant_legitime_list', 'enfant_legitime_detail',
        'enfant_legitime_create', 'enfant_legitime_update',
        'enfant_legitime_delete',
    ),
    'visites': (
        'visite_list', 'visite_detail', 'visite_create',
        'visite_update', 'visite_delete',
    ),
}

for _categorie, _noms_vues in _vues_reservees_a_centrale.items():
    _message_acces = (
        f"Vous n'êtes pas autorisé à accéder aux données des {_categorie}."
    )
    for _nom_vue in _noms_vues:
        globals()[_nom_vue] = acces_centrale_ou_superuser(
            _message_acces,
            globals()[_nom_vue],
        )

for _categorie, _noms_vues in _vues_eglise_ou_centrale.items():
    _message_acces = (
        f"Vous n'êtes pas autorisé à accéder aux données des {_categorie}."
    )
    for _nom_vue in _noms_vues:
        globals()[_nom_vue] = acces_centrale_ou_eglise(
            _message_acces,
        )(globals()[_nom_vue])


# =====================================================================
#  EXPORT EXCEL DES LISTES AFFICHÉES (Utilisateur_Eglise, Admin_Financier, ...)
# =====================================================================
EXPORT_MAX_LIGNES = 20000
EXPORT_MAX_COLONNES = 60


def _cellule_sure(valeur):
    """Texte de cellule : tronqué et neutralisé contre l'injection de formule Excel."""
    texte = '' if valeur is None else str(valeur).strip()
    texte = texte[:2000]
    if texte[:1] in ('=', '+', '-', '@'):
        texte = "'" + texte
    return texte


@login_required(login_url='connexion')
def export_excel(request):
    """Reçoit le tableau affiché à l'écran (titre, en-têtes, lignes) et le
    renvoie sous forme de fichier Excel (.xlsx). Aucune donnée n'est lue en
    base : l'export contient exactement ce que l'utilisateur voit déjà."""
    import json
    from io import BytesIO
    from django.http import HttpResponse
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    if request.method != 'POST':
        return redirect('accueil')
    try:
        donnees = json.loads(request.POST.get('donnees', ''))
        entetes = [_cellule_sure(h) for h in donnees['entetes']][:EXPORT_MAX_COLONNES]
        lignes = donnees['lignes'][:EXPORT_MAX_LIGNES]
        titre = _cellule_sure(donnees.get('titre') or 'Liste')
    except (ValueError, KeyError, TypeError):
        messages.error(request, "Export impossible : données invalides.")
        return redirect('accueil')

    classeur = Workbook()
    feuille = classeur.active
    feuille.title = (''.join(c for c in titre if c not in '[]:*?/\\') or 'Liste')[:31]
    eglise_nom = ''
    profil = getattr(request.user, 'profil', None)
    if profil and profil.eglise_id:
        eglise_nom = profil.eglise.nom_eglise
    feuille.append([f"{titre}{' — ' + eglise_nom if eglise_nom else ''}"])
    feuille['A1'].font = Font(bold=True, size=13)
    feuille.append([f"Exporté le {timezone.localtime().strftime('%d/%m/%Y à %H:%M')} par {request.user.get_username()}"])
    feuille.append([])
    feuille.append(entetes)
    for cellule in feuille[4]:
        cellule.font = Font(bold=True, color='FFFFFF')
        cellule.fill = PatternFill('solid', fgColor='013947')
        cellule.alignment = Alignment(vertical='center', wrap_text=True)
    for ligne in lignes:
        if isinstance(ligne, list):
            feuille.append([_cellule_sure(v) for v in ligne][:EXPORT_MAX_COLONNES])
    for indice, _ in enumerate(entetes, start=1):
        largeur = max(
            [len(str(entetes[indice - 1]))] + [
                len(str(l[indice - 1])) for l in lignes[:300]
                if isinstance(l, list) and len(l) >= indice
            ]
        )
        feuille.column_dimensions[get_column_letter(indice)].width = min(max(largeur + 2, 10), 45)
    feuille.freeze_panes = 'A5'

    tampon = BytesIO()
    classeur.save(tampon)
    nom_fichier = ''.join(c if c.isalnum() else '_' for c in titre)[:40] or 'liste'
    reponse = HttpResponse(
        tampon.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    reponse['Content-Disposition'] = f'attachment; filename="{nom_fichier}_{timezone.localdate():%Y%m%d}.xlsx"'
    return reponse

#=============== Permettre la création de pasteur pour son eglise avec le compte admin_eglise =======================
#=============== permettre la création de l'historique  des pasteurs en utilisant la class affectation pour une saisie libre sans foreign key. pour son eglise avec le compte admin_eglise =======================
