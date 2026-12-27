# -*- coding: utf-8 -*-
"""CRUD des options facturables pour une réservation de salle."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render

from AppInvite.utils import tracer_auteur

from .form import OptionLocationSalleForm
from .models import OptionLocationSalle
from .views import (
    a_le_droit, droit_requis, eglise_connectee, eglise_de_saisie, is_admin_financier,
    paginer,
)

SOUS_MENU = '/finance/prix-location/'


def _options_visibles(request):
    qs = OptionLocationSalle.objects.select_related('eglise')
    if is_admin_financier(request):
        return qs
    eglise = eglise_connectee(request)
    return qs.filter(eglise=eglise) if eglise else qs.none()


def _option_a_gerer_ou_404(request, pk):
    eglise = eglise_de_saisie(request)
    return get_object_or_404(
        OptionLocationSalle.objects.select_related('eglise'),
        pk=pk, eglise=eglise if eglise is not None else None,
    )


@login_required(login_url='connexion')
def option_location_list(request):
    if not (is_admin_financier(request) or a_le_droit(request, 'lire', SOUS_MENU)):
        messages.error(request, "Votre profil n'est pas autorisé à consulter les options de location.")
        return redirect('accueil')
    search = request.GET.get('search', '').strip()
    qs = _options_visibles(request)
    if search:
        qs = qs.filter(Q(libelle__icontains=search) | Q(eglise__nom_eglise__icontains=search))
    return render(request, 'option_location_list.html', {
        'options': paginer(request, qs.order_by('eglise__nom_eglise', 'libelle')),
        'search': search,
        'peut_creer': a_le_droit(request, 'creer', SOUS_MENU),
        'peut_modifier': a_le_droit(request, 'modifier', SOUS_MENU),
        'peut_supprimer': a_le_droit(request, 'supprimer', SOUS_MENU),
        'admin_financier': is_admin_financier(request),
    })


def _formulaire(request, objet=None):
    eglise = objet.eglise if objet else eglise_de_saisie(request)
    if eglise is None:
        messages.error(request, "Connectez-vous avec un compte rattaché à une église pour gérer ses options.")
        return redirect('option_location_list')
    if request.method == 'POST':
        form = OptionLocationSalleForm(request.POST, instance=objet, eglise=eglise)
        if form.is_valid():
            option = form.save(commit=False)
            option.eglise = eglise
            tracer_auteur(request, option, creation=objet is None)
            option.save()
            messages.success(request, f"Option « {option.libelle} » enregistrée avec succès.")
            return redirect('option_location_list')
    else:
        form = OptionLocationSalleForm(instance=objet, eglise=eglise)
    return render(request, 'option_location_form.html', {
        'form': form, 'objet': objet,
        'title': "Modifier l'option" if objet else "Nouvelle option de location",
    })


@login_required(login_url='connexion')
@droit_requis('creer', SOUS_MENU)
def option_location_create(request):
    return _formulaire(request)


@login_required(login_url='connexion')
@droit_requis('modifier', SOUS_MENU)
def option_location_update(request, pk):
    return _formulaire(request, _option_a_gerer_ou_404(request, pk))


@login_required(login_url='connexion')
@droit_requis('supprimer', SOUS_MENU)
def option_location_delete(request, pk):
    option = _option_a_gerer_ou_404(request, pk)
    nb_reservations = option.reservations.count()
    if request.method == 'POST':
        try:
            option.delete()
            messages.success(request, f"Option « {option.libelle} » supprimée.")
        except ProtectedError:
            messages.error(
                request,
                f"Suppression impossible : « {option.libelle} » est utilisée par "
                f"{nb_reservations} réservation(s). Modifiez le tarif à la place.",
            )
        return redirect('option_location_list')
    return render(request, 'option_location_confirm_delete.html', {
        'objet': option, 'nb_reservations': nb_reservations,
    })
