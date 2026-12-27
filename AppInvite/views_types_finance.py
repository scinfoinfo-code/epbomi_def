# -*- coding: utf-8 -*-
"""CRUD des types de la finance : TypeEntree (entrées) et TypeSortie (sorties).

Un seul code pour les deux, seule la configuration (CONFIGS) change. Les types
sont communs à toutes les églises : accès réservé à l'Admin église (comme la
création à la volée depuis la saisie de trésorerie).
La suppression d'un type déjà utilisé par un mouvement est refusée (PROTECT) :
on propose de le désactiver, il disparaît alors des listes de saisie.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.db.models.deletion import ProtectedError
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.shortcuts import get_object_or_404, redirect, render

from AppInvite.utils import tracer_auteur  # noqa: F401  (types sans champs de traçabilité)

from .form import TypeEntreeCrudForm, TypeSortieCrudForm
from .models import TypeEntree, TypeSortie
from . import views
from .views import droit_requis, paginer

CONFIGS = {
    'entree': {
        'Model': TypeEntree, 'Form': TypeEntreeCrudForm, 'prefix': 'type_entree',
        'titre': "Types d'entrée", 'titre_un': "type d'entrée", 'icone': 'fas fa-arrow-down',
        'article': 'le', 'ajouter': "Ajouter un type d'entrée",
    },
    'sortie': {
        'Model': TypeSortie, 'Form': TypeSortieCrudForm, 'prefix': 'type_sortie',
        'titre': "Types de sortie", 'titre_un': "type de sortie", 'icone': 'fas fa-arrow-up',
        'article': 'le', 'ajouter': "Ajouter un type de sortie",
    },
}


def _urls(cfg):
    p = cfg['prefix']
    return {k: f"{p}_{k}" for k in ('list', 'create', 'update', 'delete')}


def _liste(request, cfg):
    Model = cfg['Model']
    search = request.GET.get('search', '').strip()
    actif = request.GET.get('actif', '').strip()
    types = Model.objects.annotate(nb_mouvements=Count('mouvements'))
    if search:
        types = types.filter(Q(libelle__icontains=search))
    if actif in ('1', '0'):
        types = types.filter(actif=(actif == '1'))
    return render(request, 'type_finance_list.html', {
        'types': paginer(request, types.order_by('libelle')), 'search': search, 'actif': actif,
        'cfg': cfg, 'urls': _urls(cfg),
    })


def _formulaire(request, cfg, pk=None):
    Model, Form = cfg['Model'], cfg['Form']
    objet = get_object_or_404(Model, pk=pk) if pk else None
    if request.method == 'POST':
        form = Form(request.POST, instance=objet)
        if form.is_valid():
            obj = form.save()
            messages.success(request, f"{cfg['titre_un'].capitalize()} « {obj.libelle} » enregistré avec succès.")
            return redirect(_urls(cfg)['list'])
    else:
        form = Form(instance=objet, initial={} if objet else {'actif': True})
    titre = f"Modifier le {cfg['titre_un']}" if objet else f"Nouveau {cfg['titre_un']}"
    return render(request, 'type_finance_form.html', {
        'form': form, 'objet': objet, 'title': titre, 'cfg': cfg, 'urls': _urls(cfg),
    })


def _suppression(request, cfg, pk):
    objet = get_object_or_404(cfg['Model'], pk=pk)
    nb = objet.mouvements.count()
    if request.method == 'POST':
        try:
            objet.delete()
            messages.success(request, f"{cfg['titre_un'].capitalize()} « {objet.libelle} » supprimé.")
        except ProtectedError:
            messages.error(
                request,
                f"Suppression impossible : « {objet.libelle} » est utilisé par {nb} mouvement(s). "
                "Décochez « Actif » pour ne plus le proposer à la saisie.")
        return redirect(_urls(cfg)['list'])
    return render(request, 'type_finance_confirm_delete.html', {
        'objet': objet, 'nb_mouvements': nb, 'cfg': cfg, 'urls': _urls(cfg),
    })


# Sous-menu (grille « Droits par profil ») de chaque type : le droit se règle par profil.
SOUS_MENUS = {'entree': '/finance/types-entree/', 'sortie': '/finance/types-sortie/'}


def _vue(fonction, cle, action):
    def vue(request, *args, **kwargs):
        return fonction(request, CONFIGS[cle], *args, **kwargs)
    return droit_requis(action, SOUS_MENUS[cle])(vue)


type_entree_list = _vue(_liste, 'entree', 'lire')
type_entree_update = _vue(_formulaire, 'entree', 'modifier')
type_entree_delete = _vue(_suppression, 'entree', 'supprimer')
type_sortie_list = _vue(_liste, 'sortie', 'lire')
type_sortie_update = _vue(_formulaire, 'sortie', 'modifier')
type_sortie_delete = _vue(_suppression, 'sortie', 'supprimer')


def _creer(cle):
    def vue(request):
        return _formulaire(request, CONFIGS[cle])
    return droit_requis('creer', SOUS_MENUS[cle])(vue)


type_entree_create = _creer('entree')
_type_sortie_nouveau = _creer('sortie')


def type_sortie_create(request):
    """Même adresse que la création « à la volée » depuis la saisie de trésorerie
    (POST sans champ `crud` : ancien comportement, via views.type_sortie_create) ;
    GET ou POST du formulaire du CRUD (champ caché `crud`) : page de création."""
    if request.method == 'GET' or request.POST.get('crud'):
        return _type_sortie_nouveau(request)
    return views.type_sortie_create(request)


# ---------------------------------------------------------------------
#  Création « en un clic » depuis les formulaires (trésorerie, engagement)
# ---------------------------------------------------------------------
def _creer_ajax(cle):
    """Crée un type sans quitter la page de saisie et renvoie du JSON
    ({ok, id, libelle}) : le formulaire ajoute l'option et la sélectionne.
    Si le libellé existe déjà (casse ignorée), on renvoie l'existant (réactivé
    s'il était désactivé) au lieu d'une erreur."""
    cfg = CONFIGS[cle]

    @require_POST
    def vue(request):
        if not request.user.is_authenticated:
            return JsonResponse({'ok': False, 'erreur': "Session expirée, reconnectez-vous."}, status=401)
        if not views.peut_creer_type_finance(request):
            return JsonResponse({'ok': False, 'erreur': "Vous n'avez pas le droit de créer un type."}, status=403)
        Model = cfg['Model']
        libelle = ' '.join((request.POST.get('libelle') or '').split())
        if not libelle:
            return JsonResponse({'ok': False, 'erreur': "Saisissez un libellé."}, status=400)
        if len(libelle) > 100:
            return JsonResponse({'ok': False, 'erreur': "100 caractères maximum."}, status=400)
        libelle = libelle[0].upper() + libelle[1:]
        existant = Model.objects.filter(libelle__iexact=libelle).first()
        if existant:
            if not existant.actif:
                existant.actif = True
                existant.save(update_fields=['actif'])
            return JsonResponse({'ok': True, 'id': existant.pk, 'libelle': existant.libelle, 'existant': True})
        obj = Model.objects.create(libelle=libelle, actif=True)
        return JsonResponse({'ok': True, 'id': obj.pk, 'libelle': obj.libelle, 'existant': False})

    return vue


type_entree_ajax = _creer_ajax('entree')
type_sortie_ajax = _creer_ajax('sortie')
