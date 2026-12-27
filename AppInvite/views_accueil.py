"""Programmes d'accueil (en-têtes) et invités rattachés."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render

from .form import ProgrammeAccueilForm
from .models import ProgrammeAccueil
from .views import a_le_droit, donnees_de_eglise, paginer


def _visibles(request):
    return donnees_de_eglise(ProgrammeAccueil.objects.all(), request).select_related('eglise')


@login_required(login_url='connexion')
def programme_accueil_list(request):
    programmes = _visibles(request).annotate(nb=Count('invites')).order_by('-date_programme', '-pk')
    return render(request, 'programme_accueil_list.html', {'programmes': paginer(request, programmes)})


@login_required(login_url='connexion')
def programme_accueil_detail(request, pk):
    programme = get_object_or_404(_visibles(request), pk=pk)
    peut_modifier = a_le_droit(request, 'modifier', '/invites/')
    form = ProgrammeAccueilForm(initial={
        'date_programme': programme.date_programme, 'nom_programme': programme.nom_programme,
        'natureprogramme': programme.natureprogramme})
    if request.method == 'POST' and peut_modifier:
        form = ProgrammeAccueilForm(request.POST)
        if form.is_valid():
            valeurs = dict(form.cleaned_data)
            valeurs['natureprogramme'] = valeurs['natureprogramme'] or 'Aucun'
            for champ, valeur in valeurs.items():
                setattr(programme, champ, valeur)
            try:
                with transaction.atomic():
                    programme.save()
                    programme.invites.update(**valeurs)   # les invités suivent leur en-tête
                messages.success(request, "Programme corrigé.")
                return redirect('programme_accueil_detail', pk=pk)
            except IntegrityError:
                messages.error(request, "Un programme identique existe déjà.")
                return redirect('programme_accueil_detail', pk=pk)
    return render(request, 'programme_accueil_detail.html', {
        'p': programme, 'invites': programme.invites.order_by('nom_inv', 'prenoms_inv'),
        'form': form, 'peut_modifier': peut_modifier,
    })
