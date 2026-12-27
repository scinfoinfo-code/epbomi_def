# -*- coding: utf-8 -*-
"""
Politique d'accès centralisée par PROFIL (rôle).

Un seul endroit décide ce que chaque profil a le droit de faire ; il est utilisé par :
  * le middleware (blocage des URLs interdites),
  * le context processor (menus affichés et boutons masqués),
  * les vues (redirection après connexion, filtrage des données).

Principe
--------
Les droits sont des DONNÉES (table AutorisationRole, écran « Droits par profil ») :
pour chaque profil et chaque sous-menu (donc chaque « classe » gérée : Trésorerie,
Réservations de salles, Membres...), on coche Lire / Créer / Modifier / Supprimer.
  * Un sous-menu coché « Lire » s'affiche dans le menu de ce profil.
  * Créer / Modifier / Supprimer autorisent les vues de création, de modification
    (ou de changement de statut) et de suppression de ce sous-menu.
  * Les droits globaux s'appliquent par défaut ; une personnalisation d'église les
    remplace pour les utilisateurs de ce profil dans cette église.

Exceptions (non paramétrables) :
  ADMIN_EGLISE                droits complets sur les données de son église
  UTILISATEUR                  droits complets sur l'église active, choisie dans l'application
  Les deux profils (avec le superutilisateur) peuvent créer des comptes et attribuer les profils.
  OPERATEUR_MOBILE            saisie des invités uniquement (interface mobile)

Ce qui reste hors de la matrice : le FILTRAGE DES DONNÉES (église, ministère), fait par
les vues. Un profil rattaché à une église ne voit que les données de son église.
"""
from .models import ACTIONS_CRUD, AutorisationRole, Profil

# Pages accessibles à tout compte connecté (changement de mot de passe, etc.)
NOMS_COMMUNS = {
    'connexion', 'connexion_allusers', 'deconnexion',
    'changer_mot_de_passe_obligatoire',
}

# Pages d'accueil (tableau de bord). Pour un profil paramétrable, le tableau de bord est
# un sous-menu comme les autres (« Tableau de bord », URL /accueil/) : il s'affiche et
# s'ouvre seulement si « Lire » est coché dans « Droits par profil ». Sinon le profil est
# envoyé sur son premier sous-menu lisible (voir page_accueil), jamais sur une page figée
# dans le code.
NOMS_ACCUEIL = {'accueil', 'menu', 'dashboard_graphique_sexe'}
URL_TABLEAU_DE_BORD = '/accueil/'

# Pages d'appoint dont l'adresse ne se trouve sous aucun sous-menu, ou dont l'action
# n'est pas déductible du nom : nom de vue -> (URL du sous-menu de rattachement, action).
RATTACHEMENTS = {
    # Création d'un type d'entrée / de sortie depuis la saisie d'une opération (JSON)
    'type_entree_ajax': ('/finance/', 'creer'),
    'type_sortie_ajax': ('/finance/', 'creer'),
    # Inscription d'une personne à un engagement (POST JSON)
    'engagement_personne_enregistrer': ('/finance/engagements/', 'creer'),
    # Saisie en série des versements d'un engagement (recherche = lecture, enregistrement = création)
    'engagement_versement_recherche': ('/finance/engagements/', 'lire'),
    'engagement_versement_serie': ('/finance/engagements/', 'creer'),
    # États imprimables rattachés à un rapport
    'rapport_chronopastoral_eglise': ('/chrono-pastorals/', 'lire'),
    'rapport_parcours_missionnaire': ('/rapports/pasteur/', 'lire'),
    'rapport_pdf_invites_bapteme': ('/rapports/parcours-spirituel/', 'lire'),
}

# L'export Excel envoie le tableau déjà affiché (POST) : il ne modifie aucune donnée.
# Autorisé dès que le profil a au moins un droit de lecture.
NOMS_EXPORT = {'export_excel'}

# Sous-menus RÉSERVÉS à l'administrateur global (superutilisateur « admin Django » et profil
# « Utilisateur (administration Django) ») : ni affichés ni accessibles pour l'Admin église.
# « Ministères & Départements » est la liste commune à toutes les églises.
URLS_ADMIN_GLOBAL = ('/ministeres-departements/',)


def est_admin_global(user):
    """Superutilisateur ou profil « Utilisateur » (administration Django)."""
    if not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    profil = getattr(user, 'profil', None)
    return bool(profil and profil.role == Profil.ROLE_UTILISATEUR)


def chemin_reserve_admin_global(chemin):
    """True si `chemin` appartient à un sous-menu réservé à l'administrateur global."""
    return any(_correspond(chemin, url) for url in URLS_ADMIN_GLOBAL)


class Droits:
    """Droits d'un profil sur une page (un sous-menu). Attributs booléens :
    lire, creer, modifier, supprimer."""

    __slots__ = ('lire', 'creer', 'modifier', 'supprimer')

    def __init__(self, lire=False, creer=False, modifier=False, supprimer=False):
        self.lire = lire
        self.creer = creer
        self.modifier = modifier
        self.supprimer = supprimer

    @classmethod
    def depuis(cls, autorisation):
        return cls(
            autorisation.peut_lire, autorisation.peut_creer,
            autorisation.peut_modifier, autorisation.peut_supprimer,
        )

    def peut(self, action):
        return bool(getattr(self, action, False))

    @property
    def ecriture(self):
        return self.creer or self.modifier or self.supprimer

    def __repr__(self):
        return (f'Droits(lire={self.lire}, creer={self.creer}, '
                f'modifier={self.modifier}, supprimer={self.supprimer})')


DROITS_COMPLETS = Droits(True, True, True, True)
AUCUN_DROIT = Droits()


def role_de(user):
    profil = getattr(user, 'profil', None)
    return profil.role if profil else None


def acces_complet(user):
    """Superutilisateur, compte sans profil (cas historique), Admin église, Utilisateur."""
    if user.is_superuser:
        return True
    profil = getattr(user, 'profil', None)
    return profil is None or profil.acces_complet


def peut_gerer_comptes(user):
    """Seuls le superutilisateur, l'Admin église et l'Utilisateur créent des comptes
    et attribuent les profils."""
    if not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    profil = getattr(user, 'profil', None)
    return bool(profil and profil.peut_gerer_comptes)


def peut_editer_droits(user):
    """Qui peut modifier les droits globaux par défaut (pas les personnalisations locales)."""
    if not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    profil = getattr(user, 'profil', None)
    return bool(profil and profil.role == Profil.ROLE_UTILISATEUR)


def gestionnaire_global(user):
    """Compte qui gère les comptes de TOUTES les églises (superutilisateur / Utilisateur)."""
    return peut_editer_droits(user)


def droits_du_profil(profil):
    """Droits d'un profil paramétrable : liste [(url du sous-menu, AutorisationRole)],
    du sous-menu le plus spécifique au plus général. Une requête, mémorisée sur l'objet
    `profil` (donc valable pour la durée d'une requête : un changement de droits est
    pris en compte immédiatement)."""
    memo = getattr(profil, '_droits_sous_menus', None)
    if memo is None:
        qs = AutorisationRole.objects.filter(role=profil.role)
        if profil.eglise_id:
            droits_eglise = qs.filter(eglise_id=profil.eglise_id)
            qs = droits_eglise if droits_eglise.exists() else qs.filter(eglise__isnull=True)
        else:
            qs = qs.filter(eglise__isnull=True)
        qs = qs.filter(sous_menu__actif=True).select_related('sous_menu', 'sous_menu__menu')
        memo = sorted(((a.sous_menu.url, a) for a in qs), key=lambda t: len(t[0]), reverse=True)
        profil._droits_sous_menus = memo
    return memo


def _correspond(chemin, url):
    return chemin == url or chemin.startswith(url.rstrip('/') + '/')


def droits_pour_chemin(profil, chemin):
    """Droits du profil pour l'adresse `chemin` (sous-menu le plus spécifique qui la
    contient). None si aucun sous-menu actif ne couvre cette adresse."""
    if profil.acces_complet:
        return DROITS_COMPLETS
    for url, autorisation in droits_du_profil(profil):
        if _correspond(chemin, url):
            return Droits.depuis(autorisation)
    return None


def droits_du_sous_menu(profil, url_sous_menu):
    """Droits du profil sur le sous-menu d'URL exacte `url_sous_menu`."""
    if profil.acces_complet:
        return DROITS_COMPLETS
    for url, autorisation in droits_du_profil(profil):
        if url == url_sous_menu:
            return Droits.depuis(autorisation)
    return None


def action_requise(url_name, chemin, methode):
    """Action CRUD que demande une requête : lire, creer, modifier ou supprimer.

    Déduite du nom de la vue (*_create, *_update, *_statut, *_delete), à défaut de
    l'adresse (/new/, /edit/, /delete/...), à défaut de la méthode HTTP : toute requête
    qui écrit exige au moins « modifier »."""
    if url_name in RATTACHEMENTS:
        return RATTACHEMENTS[url_name][1]
    nom = url_name or ''
    if nom.endswith('_create'):
        return 'creer'
    if nom.endswith('_delete'):
        return 'supprimer'
    if nom.endswith(('_update', '_statut')):
        return 'modifier'
    if '/new/' in chemin or '/nouveau/' in chemin:
        return 'creer'
    if '/delete/' in chemin or '/supprimer/' in chemin:
        return 'supprimer'
    if '/edit/' in chemin or '/modifier/' in chemin or '/affecter' in chemin:
        return 'modifier'
    return 'lire' if methode in ('GET', 'HEAD', 'OPTIONS') else 'modifier'


def acces_autorise(profil, url_name, chemin, methode):
    """True si le profil paramétrable `profil` peut effectuer cette requête."""
    if profil.acces_complet:
        return True
    if url_name in NOMS_COMMUNS:
        return True
    if url_name in NOMS_EXPORT:
        return any(a.peut_lire for _, a in droits_du_profil(profil))
    if url_name in RATTACHEMENTS:
        url_sous_menu, action = RATTACHEMENTS[url_name]
        droits = droits_du_sous_menu(profil, url_sous_menu)
    else:
        action = action_requise(url_name, chemin, methode)
        droits = droits_pour_chemin(profil, chemin)
    return bool(droits and droits.peut(action))


def tableau_de_bord_autorise(profil):
    """True si le profil peut ouvrir le tableau de bord (accueil) : accès complet, ou
    « Lire » coché sur le sous-menu /accueil/."""
    if profil is None or profil.acces_complet:
        return True
    droits = droits_du_sous_menu(profil, URL_TABLEAU_DE_BORD)
    return bool(droits and droits.lire)


def page_accueil(profil):
    """Adresse du premier sous-menu lisible du profil (ordre du menu puis du sous-menu),
    hors tableau de bord ; None s'il n'a aucun droit de lecture. Calculée à partir des
    cases cochées : aucune page d'atterrissage n'est écrite dans le code."""
    if profil is None or profil.acces_complet:
        return None
    lisibles = [
        a.sous_menu for _, a in droits_du_profil(profil)
        if a.peut_lire and a.sous_menu.url != URL_TABLEAU_DE_BORD
    ]
    if not lisibles:
        return None
    premier = min(lisibles, key=lambda sm: (sm.menu.ordre, sm.ordre, sm.pk))
    return premier.url


def cible_apres_connexion(profil):
    """Où envoyer un profil paramétrable après connexion : le tableau de bord s'il y a
    droit, sinon son premier sous-menu lisible, sinon l'accueil (qui affichera « Accès
    refusé »). Retourne un nom d'URL ou une adresse (redirect() accepte les deux)."""
    if tableau_de_bord_autorise(profil):
        return 'accueil'
    return page_accueil(profil) or 'accueil'


def ids_sous_menus_lisibles(profil):
    """Identifiants des sous-menus à afficher dans le menu (droit « Lire »)."""
    return [a.sous_menu_id for _, a in droits_du_profil(profil) if a.peut_lire]


def est_lecture_seule(profil, droits_page=None):
    """True pour un profil paramétrable qui n'a aucun droit d'écriture sur la page
    courante (`droits_page`) ou, hors sous-menu, sur aucun sous-menu : l'interface
    affiche alors la barre « Exporter en Excel / Imprimer » et masque les boutons
    d'écriture."""
    if profil is None or profil.acces_complet or profil.role == Profil.ROLE_OPERATEUR_MOBILE:
        return False
    if droits_page is not None:
        return not droits_page.ecriture
    return not any(
        a.peut_creer or a.peut_modifier or a.peut_supprimer for _, a in droits_du_profil(profil)
    )
