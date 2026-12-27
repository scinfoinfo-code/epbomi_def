# -*- coding: utf-8 -*-
"""CRUD des cultes (date, orateur, thème, référence biblique, résumé du message).

Même logique que les programmes d'activités (views_programmes) : l'église vient toujours
du profil / de l'église active, jamais du formulaire, et un compte ne voit que les cultes
de son église. Les droits (Lire / Créer / Modifier / Supprimer) sont ceux du sous-menu
« Cultes » (/cultes/), gérés dans « Droits par profil » : les noms de routes se terminent
par _create, _update et _delete pour que le middleware déduise l'action demandée.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils import timezone

from .form import CulteForm
from .models import Culte
from .views import eglise_de_saisie, paginer, parse_date_fr
from .views_programmes import _eglise_objet, _formulaire

CHAMPS_RECHERCHE = ['NomCompletOrateurCulte', 'FonctionOrateurCulte',
                    'ThemeTraiteCulte', 'RefBibliqueCulte']


def _imprime_par(request):
    return request.user.get_full_name() or request.user.get_username()


def _cultes_filtres(request):
    """Cultes de l'église active, filtrés par recherche et par période (JJ/MM/AAAA).
    Utilisé par la liste ET par l'état imprimable : mêmes critères, mêmes résultats."""
    eglise = eglise_de_saisie(request)
    qs = Culte.objects.select_related('eglise')
    qs = qs.filter(eglise=eglise) if eglise else qs.none()
    f = {
        'search': request.GET.get('search', '').strip(),
        'date_debut': request.GET.get('date_debut', '').strip(),
        'date_fin': request.GET.get('date_fin', '').strip(),
    }
    if f['search']:
        filtre = Q()
        for champ in CHAMPS_RECHERCHE:
            filtre |= Q(**{f'{champ}__icontains': f['search']})
        qs = qs.filter(filtre)
    debut, fin = parse_date_fr(f['date_debut']), parse_date_fr(f['date_fin'])
    if debut:
        qs = qs.filter(date_Culte__gte=debut)
    if fin:
        qs = qs.filter(date_Culte__lte=fin)
    return qs.order_by('-date_Culte', '-pk'), f


@login_required(login_url='connexion')
def culte_list(request):
    cultes, f = _cultes_filtres(request)
    return render(request, 'culte_list.html', {
        'cultes': paginer(request, cultes),
        'search': f['search'], 'date_debut': f['date_debut'], 'date_fin': f['date_fin'],
        'query_string': request.GET.urlencode(), 'title': 'Cultes',
    })


@login_required(login_url='connexion')
def culte_liste_etat(request):
    """État imprimable de la LISTE des cultes (mêmes filtres que l'écran « Cultes »)."""
    cultes, f = _cultes_filtres(request)
    lignes = list(cultes)
    filtres_txt = []
    if f['date_debut'] or f['date_fin']:
        filtres_txt.append(f"Période : du {f['date_debut'] or '…'} au {f['date_fin'] or '…'}")
    else:
        filtres_txt.append("Période : toutes dates")
    if f['search']:
        filtres_txt.append(f"Recherche : {f['search']}")
    return render(request, 'culte_liste_etat.html', {
        'cultes': lignes, 'total': len(lignes), 'filtres_txt': filtres_txt,
        'numero_etat': "LST-CUL-" + timezone.localdate().strftime('%Y%m%d'),
        'search': f['search'], 'date_debut': f['date_debut'], 'date_fin': f['date_fin'],
        'query_string': request.GET.urlencode(),
        'imprime_par': _imprime_par(request),
    })


@login_required(login_url='connexion')
def culte_create(request):
    return _formulaire(request, CulteForm, Culte, 'culte_form.html',
                       'culte_list', 'Nouveau culte')


@login_required(login_url='connexion')
def culte_detail(request, pk):
    """Fiche de consultation (et d'impression) d'un culte."""
    objet = _eglise_objet(request, Culte, pk)
    return render(request, 'culte_detail.html', {
        'objet': objet, 'title': 'Détail du culte',
    })


@login_required(login_url='connexion')
def culte_update(request, pk):
    objet = _eglise_objet(request, Culte, pk)
    return _formulaire(request, CulteForm, Culte, 'culte_form.html',
                       'culte_list', 'Modifier le culte', objet)


@login_required(login_url='connexion')
def culte_delete(request, pk):
    objet = _eglise_objet(request, Culte, pk)
    if request.method == 'POST':
        libelle = str(objet)
        objet.delete()
        messages.success(request, f"Le culte « {libelle} » a été supprimé.")
        return redirect('culte_list')
    return render(request, 'culte_confirm_delete.html', {'objet': objet})

@login_required(login_url='connexion')
def culte_imprimer(request, pk):
    """Fiche d'impression d'un culte (template culte_detail_etat.html)."""
    objet = _eglise_objet(request, Culte, pk)
    return render(request, 'culte_detail_etat.html', {
        'objet': objet, 'title': 'Impression du culte',
        'titre': 'FICHE DE CULTE',
        'numero_etat': f"CUL-{objet.pk:05d}",
        'edite_le': timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
        'edite_par': _imprime_par(request),
    })
