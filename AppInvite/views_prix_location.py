# -*- coding: utf-8 -*-
"""Module Finance : PRIX DE LOCATION DE BASE (classe PrixlocationdeBase).

CRUD : liste, création, modification, suppression.

Une ligne = une SALLE + une NATURE de programme + son PRIX PAR JOUR, pour UNE église.
Ces lignes alimentent la réservation de salles : à la sélection de la salle et de la nature,
la demande hérite du prix journalier (clé étrangère ReservationSalle.NomSalle).

Droits (grille « Droits par profil », sous-menu « Prix de location », /finance/prix-location/) :
  - lecture : Admin église, Utilisateur financier (leur église), Admin-financier (toutes les
    églises, en lecture) ;
  - création / modification / suppression : Admin église (et superutilisateur) dans leur
    propre église.
Une ligne déjà utilisée par une réservation ne peut pas être supprimée (PROTECT) : on la modifie.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render

from AppInvite.utils import tracer_auteur

from .form import PrixlocationdeBaseForm
from .models import PrixlocationdeBase
from .views import (
    a_le_droit, droit_requis, eglise_connectee, eglise_de_saisie, finance_access_required,
    is_admin_financier, paginer,
)

SOUS_MENU = '/finance/prix-location/'


def prix_visibles(request):
    """Prix que le compte peut voir : toutes les églises pour l'Admin-financier /
    superutilisateur, sinon ceux de son église."""
    qs = PrixlocationdeBase.objects.select_related('eglise')
    if is_admin_financier(request):
        return qs
    eglise = eglise_connectee(request)
    if not eglise:
        return qs.none()
    return qs.filter(eglise=eglise)


def _prix_a_gerer_ou_404(request, pk):
    """Prix que le compte peut modifier / supprimer dans son église active."""
    eglise = eglise_de_saisie(request)
    return get_object_or_404(
        PrixlocationdeBase.objects.select_related('eglise'),
        pk=pk, eglise=eglise if eglise is not None else None,
    )


@login_required(login_url='connexion')
@finance_access_required
def prix_location_list(request):
    search = request.GET.get('search', '').strip()
    salle = ' '.join(request.GET.get('salle', '').split())
    visibles = prix_visibles(request)
    qs = visibles.annotate(nb_reservations=Count('reservations'))
    if search:
        qs = qs.filter(Q(NomSalle__icontains=search) | Q(NatureProgramme__icontains=search))
    if salle:
        qs = qs.filter(NomSalle__iexact=salle)
    salles = list(dict.fromkeys(
        visibles.order_by('NomSalle').values_list('NomSalle', flat=True)))
    return render(request, 'prix_location_list.html', {
        'prix': paginer(request, qs.order_by('eglise__nom_eglise', 'NomSalle', 'NatureProgramme')),
        'search': search, 'salle': salle, 'salles': salles,
        'peut_creer': a_le_droit(request, 'creer', SOUS_MENU),
        'peut_modifier': a_le_droit(request, 'modifier', SOUS_MENU),
        'peut_supprimer': a_le_droit(request, 'supprimer', SOUS_MENU),
        'admin_financier': is_admin_financier(request),
    })


def _formulaire(request, objet=None):
    eglise = objet.eglise if objet else eglise_de_saisie(request)
    if eglise is None:
        messages.error(request, "Connectez-vous avec un compte rattaché à une église pour saisir un prix de location.")
        return redirect('prix_location_list')
    if request.method == 'POST':
        form = PrixlocationdeBaseForm(request.POST, instance=objet, eglise=eglise)
        if form.is_valid():
            prix = form.save(commit=False)
            prix.eglise = eglise
            tracer_auteur(request, prix, creation=objet is None)
            prix.save()
            messages.success(request, f"Forfait de location « {prix.NomSalle} — {prix.NatureProgramme} » enregistré avec succès.")
            return redirect('prix_location_list')
    else:
        form = PrixlocationdeBaseForm(instance=objet, eglise=eglise)
    return render(request, 'prix_location_form.html', {
        'form': form, 'objet': objet,
        'title': "Modifier le forfait de location" if objet else "Nouveau forfait de location",
    })


@login_required(login_url='connexion')
@droit_requis('creer', SOUS_MENU)
def prix_location_create(request):
    return _formulaire(request)


@login_required(login_url='connexion')
@droit_requis('modifier', SOUS_MENU)
def prix_location_update(request, pk):
    return _formulaire(request, _prix_a_gerer_ou_404(request, pk))


@login_required(login_url='connexion')
@droit_requis('supprimer', SOUS_MENU)
def prix_location_delete(request, pk):
    objet = _prix_a_gerer_ou_404(request, pk)
    nb = objet.reservations.count()
    if request.method == 'POST':
        try:
            objet.delete()
            messages.success(request, f"Forfait de location « {objet.NomSalle} — {objet.NatureProgramme} » supprimé.")
        except ProtectedError:
            messages.error(
                request,
                f"Suppression impossible : « {objet.NomSalle} — {objet.NatureProgramme} » est utilisé par "
                f"{nb} réservation(s). Modifiez le Forfait à la place.")
        return redirect('prix_location_list')
    return render(request, 'prix_location_confirm_delete.html', {'objet': objet, 'nb_reservations': nb})
