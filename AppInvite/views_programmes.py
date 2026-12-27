# -*- coding: utf-8 -*-
"""CRUD des programmes d'activités et des célébrations de la Sainte Cène."""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from AppInvite.utils import tracer_auteur
from .form import ProgrammeActiviteForm, SainteCeneForm
from .models import ProgrammeActivite, SainteCene
from .views import admin_eglise_required, eglise_de_saisie, paginer


def _eglise_objet(request, modele, pk):
    """Empêche l'accès aux enregistrements d'une autre église."""
    eglise = eglise_de_saisie(request)
    if eglise is None:
        return get_object_or_404(modele, pk=pk, eglise__isnull=True)
    return get_object_or_404(modele, pk=pk, eglise=eglise)


def _liste(request, modele, template, variable, date_field, search_fields, titre):
    eglise = eglise_de_saisie(request)
    qs = modele.objects.select_related('eglise')
    qs = qs.filter(eglise=eglise) if eglise else qs.none()
    recherche = request.GET.get('search', '').strip()
    if recherche:
        filtre = Q()
        for champ in search_fields:
            filtre |= Q(**{f'{champ}__icontains': recherche})
        qs = qs.filter(filtre)
    return render(request, template, {
        variable: paginer(request, qs.order_by(f'-{date_field}', '-pk')),
        'search': recherche, 'title': titre,
    })


@login_required(login_url='connexion')
def programme_activite_list(request):
    return _liste(request, ProgrammeActivite, 'programme_activite_list.html', 'programmes',
                  'date_programmeActivite', ['nature_programmeActivite', 'NCResponsableProgrammeActivite',
                   'TitreResponsableProgrammeActivite', 'ModerateurProgrammeActivite'],
                  "Programmes d'activités")


@login_required(login_url='connexion')
def programme_activite_create(request):
    return _formulaire(request, ProgrammeActiviteForm, ProgrammeActivite, 'programme_activite_form.html',
                       'programme_activite_list', "Nouveau programme d'activité")


@login_required(login_url='connexion')
def programme_activite_detail(request, pk):
    """Fiche de consultation (et d'impression) d'un programme d'activité."""
    objet = _eglise_objet(request, ProgrammeActivite, pk)
    return render(request, 'programme_activite_detail.html', {
        'objet': objet, 'title': "Détail du programme d'activité",
    })


@login_required(login_url='connexion')
def programme_activite_update(request, pk):
    objet = _eglise_objet(request, ProgrammeActivite, pk)
    return _formulaire(request, ProgrammeActiviteForm, ProgrammeActivite, 'programme_activite_form.html',
                       'programme_activite_list', "Modifier le programme d'activité", objet)


@login_required(login_url='connexion')
def programme_activite_delete(request, pk):
    objet = _eglise_objet(request, ProgrammeActivite, pk)
    if request.method == 'POST':
        libelle = str(objet)
        try:
            objet.delete()
        except ProtectedError:
            # Des inventaires (avant / après activité) sont rattachés à ce programme.
            messages.error(
                request,
                f"Suppression impossible : des inventaires sont rattachés au programme « {libelle} ». "
                "Supprimez d'abord ces inventaires.")
            return redirect('programme_activite_list')
        messages.success(request, f"Le programme « {libelle} » a été supprimé.")
        return redirect('programme_activite_list')
    return render(request, 'programme_activite_confirm_delete.html', {'objet': objet})


@login_required(login_url='connexion')
def sainte_cene_list(request):
    return _liste(request, SainteCene, 'sainte_cene_list.html', 'celebrations', 'DateSainteCene', [],
                  'Suivi des Saintes Cènes')


@login_required(login_url='connexion')
def sainte_cene_create(request):
    return _formulaire(request, SainteCeneForm, SainteCene, 'sainte_cene_form.html',
                       'sainte_cene_list', 'Nouvelle célébration de la Sainte Cène')


@login_required(login_url='connexion')
def sainte_cene_update(request, pk):
    objet = _eglise_objet(request, SainteCene, pk)
    return _formulaire(request, SainteCeneForm, SainteCene, 'sainte_cene_form.html',
                       'sainte_cene_list', 'Modifier la Sainte Cène', objet)


@login_required(login_url='connexion')
def sainte_cene_delete(request, pk):
    objet = _eglise_objet(request, SainteCene, pk)
    if request.method == 'POST':
        objet.delete()
        messages.success(request, 'La célébration de la Sainte Cène a été supprimée.')
        return redirect('sainte_cene_list')
    return render(request, 'sainte_cene_confirm_delete.html', {'objet': objet})


_CHAMPS_TRACE = {'date_creation', 'modifie_le', 'enregistre_par', 'modif_par'}


def _doublon_recent(modele, instance, secondes=15):
    """Vrai si un enregistrement strictement identique vient d'être créé (protection contre le double envoi)."""
    criteres = {f.attname: getattr(instance, f.attname) for f in modele._meta.concrete_fields
                if not f.primary_key and f.name not in _CHAMPS_TRACE}
    return modele.objects.filter(date_creation__gte=timezone.now() - timedelta(seconds=secondes),
                                 **criteres).exists()


def _formulaire(request, form_class, modele, template, route_liste, titre, objet=None):
    eglise = objet.eglise if objet else eglise_de_saisie(request)
    if eglise is None:
        messages.error(request, "Votre compte doit être rattaché à une église pour effectuer cette saisie.")
        return redirect(route_liste)
    if request.method == 'POST':
        form = form_class(request.POST, instance=objet)
        if form.is_valid():
            instance = form.save(commit=False)
            instance.eglise = eglise  # l'église vient du profil, jamais du formulaire
            tracer_auteur(request, instance, creation=objet is None)
            if objet is None and _doublon_recent(modele, instance):
                # double clic / double envoi : l'enregistrement existe déjà, on n'en crée pas un second
                messages.info(request, 'Cet enregistrement vient déjà d\'être effectué.')
                return redirect(route_liste)
            instance.save()
            messages.success(request, 'Enregistrement effectué avec succès.')
            return redirect(route_liste)
    else:
        form = form_class(instance=objet)
    return render(request, template, {'form': form, 'objet': objet,
                                      'title': titre, 'route_liste': route_liste})
