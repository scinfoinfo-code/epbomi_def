# -*- coding: utf-8 -*-
"""
Module Finance : ENGAGEMENTS COLLECTIFS, personnes inscrites et versements.

  PÈRE : Engagement (date, objectif, libellé, montant global)
  FILS : PersonneInscriteEngag (nom, téléphone, montant promis, cumul versé, statut)
  PETIT-FILS : VersementPersonneEngag (un versement = une ligne de trésorerie)

L'inscription d'une personne et l'enregistrement d'un versement se font dans une
petite fenêtre (popup) de la page de l'engagement : on tape le nom complet, la
recherche propose les personnes connues (déjà inscrites, anciens engagements,
membres de l'église) et complète les autres champs ; sinon on saisit une
nouvelle personne.

Chaque versement est déversé automatiquement dans la trésorerie (ligne
« entrée », voir VersementPersonneEngag.save) : les cumuls de la trésorerie
incluent donc les versements.

Droits (mêmes règles que la trésorerie) :
  - lecture   : Admin église, Utilisateur financier (leur église), Admin-financier (toutes) ;
  - création  : Admin église et Utilisateur financier (inscrire, verser) ;
  - modifier / supprimer : Admin église (et superutilisateur).
"""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, DecimalField, Exists, F, OuterRef, Prefetch, Q, Sum, Value
from django.db.models.functions import Coalesce, Replace
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from AppInvite.utils import tracer_auteur

from .form import EngagementForm, MontantField, PersonneEngagementPopupForm, TypeEntreeForm
from .models import (
    Engagement, Membre, PersonneInscriteEngag, TypeEntree, VersementPersonneEngag,
)
from .views import (
    _periode_depuis_requete, _periode_finance_par_defaut, a_le_droit, droit_requis, eglise_connectee, eglise_de_saisie,
    finance_access_required, is_admin_eglise,
    is_admin_financier, paginer, peut_creer_type_finance, ROLES_FINANCE_EGLISE,
)

ZERO = Value(0, output_field=DecimalField(max_digits=14, decimal_places=2))


def engagements_visibles(request):
    """Engagements visibles : toutes les églises pour l'Admin-financier /
    superutilisateur, uniquement la sienne pour un Admin église ou un
    Utilisateur financier."""
    qs = Engagement.objects.select_related('eglise', 'type_entree')
    if is_admin_financier(request):
        return qs
    eglise = eglise_connectee(request)
    if not eglise:
        return qs.none()
    return qs.filter(eglise=eglise)


def _engagement_de_saisie_ou_404(request, pk):
    """Engagement sur lequel le compte peut écrire : superutilisateur = tous ;
    sinon uniquement ceux de sa propre église."""
    if request.user.is_superuser:
        return get_object_or_404(Engagement, pk=pk)
    return get_object_or_404(Engagement, pk=pk, eglise=eglise_connectee(request))


def _peut_creer(request):
    return a_le_droit(request, 'creer', '/finance/engagements/')


def _peut_modifier(request):
    return a_le_droit(request, 'modifier', '/finance/engagements/')


def _avec_cumuls(qs):
    """Ajoute à chaque engagement le total promis et le total versé (une seule requête)."""
    return qs.annotate(
        agg_engage=Coalesce(Sum('personnes__montant_pers_engag'), ZERO),
        agg_verse=Coalesce(Sum('personnes__montant_total_verse'), ZERO),
        nb_personnes=Count('personnes'),
    )


# ---------------------------------------------------------------------
#  Liste (engagement = père, personnes inscrites = détail déroulant)
# ---------------------------------------------------------------------
def _engagements_filtres(request):
    """Engagements visibles + filtres de la liste (recherche, type, état, période).

    Partagé par la liste et par l'état imprimable de la liste : l'état imprimé
    reprend exactement ce qui est affiché à l'écran."""
    engagements = engagements_visibles(request)
    search = request.GET.get('search', '').strip()
    type_entree_id = request.GET.get('type_entree', '').strip()
    etat = request.GET.get('etat', '').strip()          # '' | 'en_cours' | 'solde'
    date_debut_raw, date_fin_raw, date_debut, date_fin = _periode_finance_par_defaut(request)

    if search:
        # Personne inscrite : chaque mot tapé doit se retrouver dans le nom complet
        # (« jean koua » trouve « KOUA JEAN »), ou le numéro saisi dans le téléphone
        # (avec ou sans espaces : « 07 07 » trouve « 07 07 07 07 07 »).
        inscrit = PersonneInscriteEngag.objects.filter(engagement=OuterRef('pk')).annotate(
            tel_sans_espace=Replace('telephone_pie', Value(' '), Value('')))
        chiffres = ''.join(ch for ch in search if ch.isdigit())
        par_nom = Q()
        for mot in search.split():
            par_nom &= Q(nom_complet_pie__icontains=mot)
        crit = par_nom
        if len(chiffres) >= 3 and len(chiffres) >= len(search.replace(' ', '')) - 1:
            crit = crit | Q(tel_sans_espace__icontains=chiffres)
        inscrit = inscrit.filter(crit)
        engagements = engagements.filter(
            Q(libelle_engag__icontains=search) | Q(objectif_engag__icontains=search)
            | Q(type_entree__libelle__icontains=search) | Exists(inscrit))
    if type_entree_id.isdigit():
        engagements = engagements.filter(type_entree_id=type_entree_id)
    if date_debut:
        engagements = engagements.filter(date_engagement__gte=date_debut)
    if date_fin:
        engagements = engagements.filter(date_engagement__lte=date_fin)

    engagements = _avec_cumuls(engagements)
    if etat == 'solde':
        engagements = engagements.filter(montant_global__gt=0, agg_verse__gte=F('montant_global'))
    elif etat == 'en_cours':
        engagements = engagements.filter(agg_verse__lt=F('montant_global'))
    filtres = {
        'search': search, 'type_entree_id': type_entree_id, 'etat': etat,
        'date_debut_raw': date_debut_raw, 'date_fin_raw': date_fin_raw,
    }
    return engagements, filtres


@login_required(login_url='connexion')
@finance_access_required
def engagement_list(request):
    engagements, filtres = _engagements_filtres(request)
    search, type_entree_id, etat = filtres['search'], filtres['type_entree_id'], filtres['etat']
    date_debut_raw, date_fin_raw = filtres['date_debut_raw'], filtres['date_fin_raw']

    # Totaux : UNE seule requête (les cumuls par engagement sont déjà annotés), additionnés ici.
    # Avant : 2 agrégats supplémentaires avec sous-requête sur toute la liste filtrée.
    total_global = total_engage = total_verse = 0
    for montant_global, engage, verse in engagements.order_by().values_list(
            'montant_global', 'agg_engage', 'agg_verse'):
        total_global += montant_global or 0
        total_engage += engage or 0
        total_verse += verse or 0

    # Le détail des inscrits n'est plus préchargé pour toute la page : il est chargé à la demande
    # quand on déroule une ligne (engagement_personnes_apercu).
    engagements = engagements.order_by('-date_engagement', '-pk')

    return render(request, 'engagement_list.html', {
        'engagements': paginer(request, engagements),
        'total_global': total_global,
        'total_engage': total_engage,
        'total_verse': total_verse,
        'total_reste': total_global - total_verse,
        'search': search, 'type_entree_id': type_entree_id, 'etat': etat,
        'date_debut': date_debut_raw, 'date_fin': date_fin_raw,
        'types_entree': TypeEntree.objects.filter(actif=True),
        'peut_creer': _peut_creer(request),
        'peut_modifier': _peut_modifier(request),
        'admin_financier': is_admin_financier(request),
        'query_string': request.GET.urlencode(),
    })


@login_required(login_url='connexion')
@finance_access_required
@require_GET
def engagement_personnes_apercu(request, pk):
    """Fragment HTML : inscrits d'un engagement, chargé quand on déroule la ligne de la liste."""
    engagement = get_object_or_404(engagements_visibles(request), pk=pk)
    personnes = list(engagement.personnes.only(
        'nom_complet_pie', 'telephone_pie', 'montant_pers_engag', 'date_versement',
        'montant_verse', 'montant_total_verse', 'statut_engag', 'engagement',
    ).order_by('nom_complet_pie', 'pk'))
    return render(request, 'includes/engagement_personnes_apercu.html', {'personnes': personnes})


@login_required(login_url='connexion')
@finance_access_required
def engagement_detail(request, pk):
    engagement = get_object_or_404(_avec_cumuls(engagements_visibles(request)), pk=pk)

    # Recherche par DATE de versement (JJ/MM/AAAA) : seules les personnes ayant versé dans la
    # période restent affichées, avec uniquement leurs versements de cette période.
    date_debut_raw, date_fin_raw, date_debut, date_fin = _periode_depuis_requete(request)
    # Seule la première date est saisie : on cherche les versements de cette journée.
    jour_unique = bool(date_debut and not date_fin_raw)
    if jour_unique:
        date_fin = date_debut
    date_invalide = bool((date_debut_raw and not date_debut) or (date_fin_raw and not date_fin))
    periode_active = bool(date_debut or date_fin)
    versements = VersementPersonneEngag.objects.order_by('-date', '-pk')
    filtre_periode = {}
    if date_debut:
        filtre_periode['date__gte'] = date_debut
    if date_fin:
        filtre_periode['date__lte'] = date_fin
    versements = versements.filter(**filtre_periode)

    personnes_qs = engagement.personnes.prefetch_related(Prefetch('versements', queryset=versements))
    total_periode, nb_versements_periode = 0, 0
    if periode_active:
        personnes_qs = personnes_qs.filter(
            pk__in=VersementPersonneEngag.objects.filter(
                personne__engagement=engagement, **filtre_periode).values('personne_id'))
        agg = VersementPersonneEngag.objects.filter(
            personne__engagement=engagement, **filtre_periode).aggregate(t=Sum('montant'), n=Count('pk'))
        total_periode, nb_versements_periode = agg['t'] or 0, agg['n'] or 0
    personnes = list(personnes_qs.order_by('nom_complet_pie', 'pk'))
    return render(request, 'engagement_detail.html', {
        'engagement': engagement,
        'personnes': personnes,
        'nb_soldes': sum(1 for p in personnes if p.est_solde),
        'date_debut': date_debut_raw, 'date_fin': date_fin_raw,
        'periode_active': periode_active,
        'jour_unique': jour_unique, 'date_invalide': date_invalide,
        'total_periode': total_periode, 'nb_versements_periode': nb_versements_periode,
        'peut_creer': _peut_creer(request),
        'peut_modifier': _peut_modifier(request),
        'admin_financier': is_admin_financier(request),
    })



# ---------------------------------------------------------------------
#  États imprimables : engagement(s) + personnes inscrites + versements
# ---------------------------------------------------------------------
def _contexte_etat(request, engagements, liste, numero_etat, filtres_txt=None):
    """Construit le contexte de l'état : pour chaque engagement (père), ses
    personnes inscrites (fils) et leurs versements (petits-fils), avec les totaux."""
    engagements = engagements.prefetch_related(Prefetch(
        'personnes',
        queryset=PersonneInscriteEngag.objects.order_by('nom_complet_pie', 'pk').prefetch_related(
            Prefetch('versements', queryset=VersementPersonneEngag.objects.order_by('date', 'pk'))),
    )).order_by('-date_engagement', '-pk')

    blocs = []
    tot = {'global': 0, 'engage': 0, 'verse': 0, 'personnes': 0, 'versements': 0}
    for e in engagements:
        personnes = list(e.personnes.all())
        nb_versements = sum(len(p.versements.all()) for p in personnes)
        blocs.append({
            'e': e, 'personnes': personnes, 'nb_versements': nb_versements,
            'nb_soldes': sum(1 for p in personnes if p.est_solde),
            'reste_personnes': sum(p.reste_a_verser for p in personnes),
        })
        tot['global'] += e.montant_global or 0
        tot['engage'] += e.total_engage
        tot['verse'] += e.total_verse
        tot['personnes'] += len(personnes)
        tot['versements'] += nb_versements
    tot['reste'] = tot['global'] - tot['verse']

    avec_versements = request.GET.get('versements', '1') != '0'
    requete = request.GET.copy()
    requete['versements'] = '1' if not avec_versements else '0'
    return {
        'blocs': blocs, 'tot': tot, 'liste': liste, 'numero_etat': numero_etat,
        'avec_versements': avec_versements,
        'lien_bascule': '?' + requete.urlencode(),
        'filtres_txt': filtres_txt or [],
        'admin_financier': is_admin_financier(request),
        'edite_le': timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
        'edite_par': request.user.get_full_name() or request.user.get_username(),
    }


@login_required(login_url='connexion')
@finance_access_required
def engagement_etat(request, pk):
    """ÉTAT 1/2 — État imprimable d'UN SEUL engagement (template engagement_etat.html),
    façon facture : en-tête (engagement), détail (personnes inscrites) et versements."""
    engagements = _avec_cumuls(engagements_visibles(request).filter(pk=pk))
    if not engagements.exists():
        raise Http404("Engagement introuvable.")
    contexte = _contexte_etat(request, engagements, liste=False, numero_etat=f"ENG-{pk:05d}")
    contexte['eglise_etat'] = contexte['blocs'][0]['e'].eglise.nom_eglise
    return render(request, 'engagement_etat.html', contexte)


@login_required(login_url='connexion')
@finance_access_required
def engagement_liste_etat(request):
    """ÉTAT 2/2 — État imprimable de la LISTE des engagements (template
    engagement_liste_etat.html, mêmes filtres que l'écran) : récapitulatif, puis pour
    chaque engagement ses inscrits et leurs versements."""
    engagements, f = _engagements_filtres(request)
    filtres_txt = []
    if f['date_debut_raw'] or f['date_fin_raw']:
        filtres_txt.append(f"Période : du {f['date_debut_raw'] or '…'} au {f['date_fin_raw'] or '…'}")
    if f['type_entree_id'].isdigit():
        type_entree = TypeEntree.objects.filter(pk=f['type_entree_id']).first()
        if type_entree:
            filtres_txt.append(f"Type d'entrée : {type_entree.libelle}")
    if f['etat']:
        filtres_txt.append("État : " + ("Soldés" if f['etat'] == 'solde' else "En cours"))
    if f['search']:
        filtres_txt.append(f"Recherche : {f['search']}")
    numero = "LST-ENG-" + timezone.localdate().strftime('%Y%m%d')

    contexte = _contexte_etat(request, engagements, liste=True,
                              numero_etat=numero, filtres_txt=filtres_txt)

    # Taux de réalisation = total versé / total global * 100
    tot = contexte.get('tot') or {}
    tot_versement = tot.get('verse') or 0
    tot_global = tot.get('global') or 0
    contexte['taux'] = (
        round(float(tot_versement) * 100 / float(tot_global), 1) if tot_global else 0
    )

    contexte['query_string'] = request.GET.urlencode()
    contexte.update({
        'date_debut': f['date_debut_raw'], 'date_fin': f['date_fin_raw'],
        'type_entree_id': f['type_entree_id'], 'etat_filtre': f['etat'], 'search': f['search'],
    })
    if not (f['date_debut_raw'] or f['date_fin_raw']):
        contexte['filtres_txt'].insert(0, "Période : toutes dates")
    return render(request, 'engagement_liste_etat.html', contexte)


@login_required(login_url='connexion')
@finance_access_required
def engagement_personne_etat(request, pk):
    """FICHE INDIVIDUELLE imprimable d'une personne inscrite à un engagement :
    identité, engagement concerné, montant promis, total versé, reste à verser,
    statut, et la liste de TOUS ses versements avec le cumul progressif."""
    personne = get_object_or_404(
        PersonneInscriteEngag.objects.select_related('engagement__eglise', 'engagement__type_entree'),
        pk=pk, engagement__in=engagements_visibles(request).values('pk'))
    versements = list(personne.versements.order_by('date', 'pk'))
    cumul, lignes = 0, []
    for v in versements:
        cumul += v.montant or 0
        lignes.append({'v': v, 'cumul': cumul, 'reste': max((personne.montant_pers_engag or 0) - cumul, 0)})
    return render(request, 'engagement_personne_etat.html', {
        'p': personne, 'e': personne.engagement, 'lignes': lignes,
        'total_verse': cumul,
        'reste': max((personne.montant_pers_engag or 0) - cumul, 0),
        'taux': round(100 * cumul / personne.montant_pers_engag) if personne.montant_pers_engag else 0,
        'numero_etat': f"FIC-{personne.engagement_id:05d}-{personne.pk:05d}",
        'edite_le': timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
        'edite_par': request.user.get_full_name() or request.user.get_username(),
    })


def _etat_versements(request, pk, mode):
    """États imprimables des versements d'UN engagement.

    mode « jour »    : tous les versements d'une date (une ligne par versement) ;
    mode « periode » : montants versés sur une période (une ligne par personne,
                       puis le récapitulatif par date)."""
    engagement = get_object_or_404(_avec_cumuls(engagements_visibles(request)), pk=pk)
    date_debut_raw, date_fin_raw, date_debut, date_fin = _periode_depuis_requete(request)

    erreur = ''
    if mode == 'jour':
        if not date_debut:
            erreur = "Saisissez une date valide (JJ/MM/AAAA) pour imprimer les versements d'une journée."
        elif date_fin_raw and date_fin != date_debut:
            erreur = "Pour une seule journée, laissez « au » vide (ou utilisez l'état de la période)."
        date_fin = date_debut
    elif not (date_debut and date_fin):
        erreur = "Saisissez les deux dates (du … au …, format JJ/MM/AAAA) pour imprimer une période."
    elif date_debut > date_fin:
        erreur = "La date de début doit précéder la date de fin."
    if erreur:
        messages.error(request, erreur)
        return redirect('engagement_detail', pk=engagement.pk)

    versements = list(
        VersementPersonneEngag.objects
        .filter(personne__engagement=engagement, date__gte=date_debut, date__lte=date_fin)
        .select_related('personne')
        .order_by('date', 'personne__nom_complet_pie', 'pk'))

    par_personne, par_date = {}, {}
    for v in versements:
        ligne = par_personne.setdefault(v.personne_id, {'p': v.personne, 'nb': 0, 'montant': 0})
        ligne['nb'] += 1
        ligne['montant'] += v.montant
        jour = par_date.setdefault(v.date, {'date': v.date, 'nb': 0, 'montant': 0})
        jour['nb'] += 1
        jour['montant'] += v.montant

    return render(request, 'engagement_versements_etat.html', {
        'e': engagement, 'mode': mode,
        'date_debut': date_debut, 'date_fin': date_fin,
        'versements': versements,
        'personnes': sorted(par_personne.values(), key=lambda l: (l['p'].nom_complet_pie, l['p'].pk)),
        'jours': list(par_date.values()),
        'total': sum(v.montant for v in versements),
        'edite_le': timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
        'edite_par': request.user.get_full_name() or request.user.get_username(),
    })


@login_required(login_url='connexion')
@finance_access_required
def engagement_versements_jour_etat(request, pk):
    return _etat_versements(request, pk, 'jour')


@login_required(login_url='connexion')
@finance_access_required
def engagement_versements_periode_etat(request, pk):
    return _etat_versements(request, pk, 'periode')


@login_required(login_url='connexion')
@finance_access_required
def engagement_export_excel(request):
    """Export Excel des engagements de la période définie (mêmes filtres que la
    liste) : 1) engagements, 2) personnes inscrites, 3) versements."""
    from io import BytesIO
    from django.http import HttpResponse
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter as L
    from .views import _cellule_sure

    engagements, flt = _engagements_filtres(request)
    engagements = engagements.prefetch_related(Prefetch(
        'personnes',
        queryset=PersonneInscriteEngag.objects.order_by('nom_complet_pie', 'pk').prefetch_related(
            Prefetch('versements', queryset=VersementPersonneEngag.objects.order_by('date', 'pk'))),
    )).order_by('-date_engagement', '-pk')
    admin_fin = is_admin_financier(request)
    fmt = '#,##0;[Red]-#,##0'
    entete_style = dict(font=Font(bold=True, color='FFFFFF'), fill=PatternFill('solid', fgColor='013947'),
                        alignment=Alignment(vertical='center', horizontal='center', wrap_text=True))

    def nouvelle_feuille(wb, titre, entetes, premiere=False):
        ws = wb.active if premiere else wb.create_sheet()
        ws.title = titre
        ws.append([_cellule_sure(f"{titre.upper()}")]); ws['A1'].font = Font(bold=True, size=14)
        ws.append([f"Période : du {flt['date_debut_raw'] or '…'} au {flt['date_fin_raw'] or '…'}"
                   + (f" — Recherche : {flt['search']}" if flt['search'] else '')])
        ws.append([f"Exporté le {timezone.localtime().strftime('%d/%m/%Y à %H:%M')} par {request.user.get_username()}"])
        ws.append([])
        ws.append(entetes)
        for c in ws[ws.max_row]:
            for k, v in entete_style.items(): setattr(c, k, v)
        ws.freeze_panes = ws.cell(row=ws.max_row + 1, column=1)
        return ws

    def total(ws, libelle, col_libelle, valeurs):
        row = [None] * ws.max_column
        row[col_libelle] = libelle
        for col, v in valeurs.items(): row[col] = v
        ws.append(row)
        for c in ws[ws.max_row]:
            c.font = Font(bold=True); c.fill = PatternFill('solid', fgColor='E8EEF1')

    def formater(ws, cols, debut):
        for row in ws.iter_rows(min_row=debut, min_col=cols[0], max_col=cols[-1]):
            for c in row:
                if c.column in cols: c.number_format = fmt

    wb = Workbook()
    # --- Feuille 1 : engagements
    ent = ['N°', 'Date', 'Libellé', 'Objectif', "Type d'entrée"] + (['Église'] if admin_fin else []) + [
        'Montant global visé', 'Total engagé', 'Total versé', 'Reste à verser', 'Inscrits']
    ws = nouvelle_feuille(wb, 'Engagements', ent, premiere=True)
    debut = ws.max_row + 1
    liste = list(engagements)
    for e in liste:
        ws.append([e.pk, e.date_engagement, _cellule_sure(e.libelle_engag), _cellule_sure(e.objectif_engag),
                   _cellule_sure(e.type_libelle or 'Engagement')]
                  + ([_cellule_sure(e.eglise.nom_eglise)] if admin_fin else [])
                  + [float(e.montant_global or 0), float(e.total_engage), float(e.total_verse),
                     float(e.reste_a_verser), len(e.personnes.all())])
        ws.cell(row=ws.max_row, column=2).number_format = 'DD/MM/YYYY'
    fin = ws.max_row
    c0 = 6 + (1 if admin_fin else 0)                                # 1re colonne de montant
    if liste:
        ws.append([])
        total(ws, 'TOTAUX', 2, {c0 - 1 + i: f'=SUM({L(c0 + i)}{debut}:{L(c0 + i)}{fin})' for i in range(4)}
              | {c0 + 3: f'=SUM({L(c0 + 4)}{debut}:{L(c0 + 4)}{fin})'})
    formater(ws, [c0, c0 + 1, c0 + 2, c0 + 3], debut)
    for i, w in enumerate([7, 12, 34, 28, 20] + ([26] if admin_fin else []) + [18, 16, 16, 16, 9], start=1):
        ws.column_dimensions[L(i)].width = w

    # --- Feuille 2 : personnes inscrites
    ws = nouvelle_feuille(wb, 'Personnes inscrites', ['Engagement', 'Nom complet', 'Téléphone', 'Montant engagé',
                                                      'Total versé', 'Reste à verser', 'Statut', 'Dernier versement'])
    debut = ws.max_row + 1
    for e in liste:
        for p in e.personnes.all():
            ws.append([_cellule_sure(e.libelle_engag), _cellule_sure(p.nom_complet_pie), _cellule_sure(p.telephone_pie),
                       float(p.montant_pers_engag or 0), float(p.montant_total_verse or 0), float(p.reste_a_verser),
                       p.statut_engag, p.date_versement])
            ws.cell(row=ws.max_row, column=8).number_format = 'DD/MM/YYYY'
    fin = ws.max_row
    if fin >= debut:
        ws.append([])
        total(ws, 'TOTAUX', 2, {3: f'=SUM(D{debut}:D{fin})', 4: f'=SUM(E{debut}:E{fin})', 5: f'=SUM(F{debut}:F{fin})'})
    formater(ws, [4, 5, 6], debut)
    for i, w in enumerate([34, 30, 16, 16, 16, 16, 12, 16], start=1):
        ws.column_dimensions[L(i)].width = w

    # --- Feuille 3 : versements
    ws = nouvelle_feuille(wb, 'Versements', ['Date', 'Engagement', 'Personne', 'Téléphone', 'Montant versé',
                                             'Observation', 'Enregistré par'])
    debut = ws.max_row + 1
    for e in liste:
        for p in e.personnes.all():
            for v in p.versements.all():
                ws.append([v.date, _cellule_sure(e.libelle_engag), _cellule_sure(p.nom_complet_pie),
                           _cellule_sure(p.telephone_pie), float(v.montant or 0), _cellule_sure(v.observation),
                           _cellule_sure(v.enregistre_par)])
                ws.cell(row=ws.max_row, column=1).number_format = 'DD/MM/YYYY'
    fin = ws.max_row
    if fin >= debut:
        ws.append([])
        total(ws, 'TOTAL DES VERSEMENTS', 3, {4: f'=SUM(E{debut}:E{fin})'})
    formater(ws, [5], debut)
    for i, w in enumerate([12, 34, 30, 16, 16, 30, 20], start=1):
        ws.column_dimensions[L(i)].width = w

    tampon = BytesIO(); wb.save(tampon)
    rep = HttpResponse(tampon.getvalue(),
                       content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    rep['Content-Disposition'] = f'attachment; filename="engagements_{timezone.localdate():%Y%m%d}.xlsx"'
    return rep


# ---------------------------------------------------------------------
#  Engagement : création / modification / suppression
# ---------------------------------------------------------------------
def _contexte_formulaire_engagement(request, form, title, engagement=None):
    return {
        'form': form, 'title': title, 'engagement': engagement,
    }


@login_required(login_url='connexion')
@droit_requis('creer', '/finance/engagements/')
def engagement_create(request):
    eglise = eglise_de_saisie(request)
    if eglise is None:
        messages.error(request, "Connectez-vous avec un compte Financier pour saisir un engagement.")
        return redirect('engagement_list')
    if request.method == 'POST':
        form = EngagementForm(request.POST, request.FILES)
        if form.is_valid():
            with transaction.atomic():
                engagement = form.save(commit=False)
                engagement.eglise = eglise
                engagement.type_entree = TypeEntree.engagement_par_defaut()   # imposé, masqué
                tracer_auteur(request, engagement, creation=True)
                engagement.save()
            messages.success(request, "Engagement enregistré. Inscrivez maintenant les personnes engagées.")
            return redirect('engagement_detail', pk=engagement.pk)
    else:
        form = EngagementForm()
    return render(request, 'engagement_form.html',
                  _contexte_formulaire_engagement(request, form, "Nouvel engagement"))


@login_required(login_url='connexion')
@droit_requis('modifier', '/finance/engagements/')
def engagement_update(request, pk):
    engagement = _engagement_de_saisie_ou_404(request, pk)
    if request.method == 'POST':
        form = EngagementForm(request.POST, request.FILES, instance=engagement)
        if form.is_valid():
            with transaction.atomic():
                modifie = form.save(commit=False)
                if modifie.type_entree_id is None:
                    modifie.type_entree = TypeEntree.engagement_par_defaut()
                tracer_auteur(request, modifie, creation=False)
                modifie.save()
                # Les lignes de trésorerie déjà générées gardent leur libellé / type à jour :
                # mise à jour GROUPÉE, et seulement si le libellé a réellement changé.
                if 'libelle_engag' in form.changed_data:
                    modifie.synchroniser_tresorerie()
            messages.success(request, "Engagement mis à jour avec succès.")
            return redirect('engagement_detail', pk=engagement.pk)
    else:
        form = EngagementForm(instance=engagement)
    return render(request, 'engagement_form.html',
                  _contexte_formulaire_engagement(request, form, "Modifier l'engagement", engagement))


@login_required(login_url='connexion')
@droit_requis('supprimer', '/finance/engagements/')
def engagement_delete(request, pk):
    engagement = _engagement_de_saisie_ou_404(request, pk)
    nb_personnes = engagement.personnes.count()
    nb_versements = VersementPersonneEngag.objects.filter(personne__engagement=engagement).count()
    if request.method == 'POST':
        if nb_versements:
            # Supprimer l'engagement retirerait aussi les versements de la trésorerie :
            # on exige de supprimer d'abord les versements, un par un, en connaissance de cause.
            messages.error(
                request,
                "Cet engagement a déjà des versements : supprimez d'abord ces versements "
                "(ils sont retirés de la trésorerie), puis l'engagement.")
            return redirect('engagement_detail', pk=engagement.pk)
        engagement.delete()
        messages.success(request, "Engagement supprimé avec succès.")
        return redirect('engagement_list')
    return render(request, 'engagement_confirm_delete.html', {
        'engagement': engagement, 'nb_personnes': nb_personnes, 'nb_versements': nb_versements,
    })


# ---------------------------------------------------------------------
#  Popup : recherche d'une personne + enregistrement (inscription / versement)
# ---------------------------------------------------------------------
@login_required(login_url='connexion')
@finance_access_required
@require_GET
def engagement_personne_recherche(request, pk):
    """Propose des personnes à partir du début du nom complet saisi.

    Sources (dans l'ordre) : 1. déjà inscrites à CET engagement ; 2. inscrites à
    un autre engagement de l'église ; 3. membres de l'église. Chaque résultat
    contient de quoi compléter la fenêtre de saisie.
    """
    engagement = get_object_or_404(engagements_visibles(request), pk=pk)
    q = ' '.join(request.GET.get('q', '').split())
    if len(q) < 2:
        return JsonResponse({'resultats': []})

    resultats, deja = [], set()

    def cle(nom):
        return ' '.join((nom or '').upper().split())

    for p in engagement.personnes.filter(nom_complet_pie__icontains=q).order_by('nom_complet_pie')[:8]:
        deja.add(cle(p.nom_complet_pie))
        resultats.append({
            'source': 'inscrit', 'personne_id': p.pk, 'nom_pie': p.nom_pie, 'prenom_pie': p.prenom_pie,
            'nom_complet': p.nom_complet_pie, 'telephone_pie': p.telephone_pie,
            'montant_pers_engag': str(p.montant_pers_engag.quantize(1)),
            'montant_total_verse': str(p.montant_total_verse.quantize(1)),
            'reste': str(p.reste_a_verser.quantize(1)), 'statut': p.statut_engag,
        })

    autres = (PersonneInscriteEngag.objects
              .filter(engagement__eglise=engagement.eglise, nom_complet_pie__icontains=q)
              .exclude(engagement=engagement).order_by('nom_complet_pie', '-pk'))
    for p in autres[:30]:
        k = cle(p.nom_complet_pie)
        if k in deja or len(resultats) >= 10:
            continue
        deja.add(k)
        resultats.append({
            'source': 'ancien', 'personne_id': None, 'nom_pie': p.nom_pie, 'prenom_pie': p.prenom_pie,
            'nom_complet': p.nom_complet_pie, 'telephone_pie': p.telephone_pie,
        })

    membres = Membre.objects.filter(eglise=engagement.eglise).filter(
        Q(nom_complet__icontains=q) | Q(nom__icontains=q) | Q(prenoms__icontains=q)).order_by('nom_complet')
    for m in membres[:30]:
        nom = (m.nom or '').strip().upper()
        prenom = (m.prenoms or '').strip().upper()
        complet = PersonneInscriteEngag.construire_nom_complet(nom, prenom) or cle(m.nom_complet)
        k = cle(complet)
        if k in deja or len(resultats) >= 10:
            continue
        deja.add(k)
        tel = m.Tel1 or m.Tel2 or m.whatsapp or ''
        resultats.append({
            'source': 'membre', 'personne_id': None, 'nom_pie': nom or complet, 'prenom_pie': prenom,
            'nom_complet': complet, 'telephone_pie': tel if tel != 'Aucun' else '',
        })
    return JsonResponse({'resultats': resultats[:10]})


@login_required(login_url='connexion')
@droit_requis('creer', '/finance/engagements/')
@require_POST
def engagement_personne_enregistrer(request, pk):
    """Enregistre la saisie de la fenêtre : crée ou met à jour la personne
    inscrite, puis ajoute son versement s'il est renseigné."""
    engagement = _engagement_de_saisie_ou_404(request, pk)
    form = PersonneEngagementPopupForm(request.POST, engagement=engagement)
    if not form.is_valid():
        return JsonResponse({
            'ok': False,
            'erreurs': {champ: [str(e) for e in erreurs] for champ, erreurs in form.errors.items()},
        }, status=400)

    d = form.cleaned_data
    personne = form.personne
    with transaction.atomic():
        if personne is None:
            personne = PersonneInscriteEngag(engagement=engagement)
            creation = True
        else:
            creation = False
            # Seul l'Admin église modifie l'identité / le montant promis d'une personne déjà
            # inscrite ; l'Utilisateur financier peut seulement ajouter un versement.
            modif_identite = (
                d['nom_pie'] != personne.nom_pie or d['prenom_pie'] != personne.prenom_pie
                or d['montant_pers_engag'] != personne.montant_pers_engag
                or (d['telephone_pie'] != personne.telephone_pie and personne.telephone_pie not in ('', 'Aucun'))
            )
            if modif_identite and not _peut_modifier(request):
                return JsonResponse({
                    'ok': False,
                    'erreurs': {'__all__': ["Seul l'administrateur de l'église peut modifier les informations "
                                            "d'une personne déjà inscrite. Vous pouvez enregistrer un versement."]},
                }, status=403)
        personne.nom_pie = d['nom_pie']
        personne.prenom_pie = d['prenom_pie']
        personne.telephone_pie = d['telephone_pie']
        personne.montant_pers_engag = d['montant_pers_engag']
        tracer_auteur(request, personne, creation=creation)
        personne.save()

        versement = None
        if d.get('montant_verse'):
            versement = VersementPersonneEngag(
                personne=personne, date=d['date_versement'], montant=d['montant_verse'])
            tracer_auteur(request, versement, creation=True)
            versement.save()     # déversé dans la trésorerie + cumul de la personne recalculé
    message = (f"{personne.nom_complet_pie} inscrit(e)" if creation else f"{personne.nom_complet_pie} mis(e) à jour") \
        + (" ; versement ajouté à la trésorerie." if versement else ".")
    messages.success(request, message)      # affiché au rechargement de la page
    return JsonResponse({'ok': True, 'cree': creation, 'versement': bool(versement),
                         'statut': personne.statut_engag, 'message': message})


# ---------------------------------------------------------------------
#  Fenêtre « Saisie en série des versements » (plusieurs versements sans fermer la fenêtre)
# ---------------------------------------------------------------------
def _json_inscrit(p):
    return {
        'id': p.pk, 'nom_complet': p.nom_complet_pie, 'telephone': p.telephone_pie or '',
        'engage': str(p.montant_pers_engag.quantize(1)), 'verse': str(p.montant_total_verse.quantize(1)),
        'reste': str(p.reste_a_verser.quantize(1)), 'statut': p.statut_engag, 'solde': p.est_solde,
    }


@login_required(login_url='connexion')
@finance_access_required
@require_GET
def engagement_versement_recherche(request, pk):
    """Personnes retrouvées par leur nom complet (tous les mots tapés, dans n'importe quel ordre)
    ou par leur numéro de téléphone (avec ou sans espaces) : `resultats` = déjà inscrites à cet
    engagement, `non_inscrits` = connues (autres engagements, membres) mais pas encore inscrites."""
    engagement = get_object_or_404(engagements_visibles(request), pk=pk)
    q = ' '.join(request.GET.get('q', '').split())
    if len(q) < 2:
        return JsonResponse({'resultats': [], 'non_inscrits': []})
    chiffres = ''.join(ch for ch in q if ch.isdigit())
    par_nom = Q()
    for mot in q.split():
        par_nom &= Q(nom_complet_pie__icontains=mot)
    crit = par_nom
    personnes = engagement.personnes.annotate(
        tel_sans_espace=Replace('telephone_pie', Value(' '), Value('')))
    par_numero = len(chiffres) >= 3 and len(chiffres) >= len(q.replace(' ', '')) - 1
    if par_numero:
        crit = crit | Q(tel_sans_espace__icontains=chiffres)
    resultats = [_json_inscrit(p) for p in personnes.filter(crit).order_by('nom_complet_pie')[:10]]
    return JsonResponse({'resultats': resultats,
                         'non_inscrits': _non_inscrits(engagement, q, chiffres if par_numero else '')})


def _non_inscrits(engagement, q, chiffres):
    """Personnes connues de l'église (autres engagements, membres) non inscrites à celui-ci."""
    def cle(nom):
        return ' '.join((nom or '').upper().split())

    deja = {cle(n) for n in engagement.personnes.values_list('nom_complet_pie', flat=True)}
    trouves = []

    def ajouter(nom, prenom, complet, telephone):
        if cle(complet) in deja or len(trouves) >= 6:
            return
        deja.add(cle(complet))
        trouves.append({'nom_pie': nom, 'prenom_pie': prenom, 'nom_complet': complet,
                        'telephone': '' if telephone in (None, 'Aucun') else telephone})

    crit_autres, crit_membres = Q(), Q()
    for mot in q.split():
        crit_autres &= Q(nom_complet_pie__icontains=mot)
        crit_membres &= (Q(nom_complet__icontains=mot) | Q(nom__icontains=mot) | Q(prenoms__icontains=mot))
    autres = PersonneInscriteEngag.objects.filter(engagement__eglise=engagement.eglise).exclude(
        engagement=engagement)
    membres = Membre.objects.filter(eglise=engagement.eglise)
    if chiffres:
        autres = autres.annotate(t=Replace('telephone_pie', Value(' '), Value('')))
        crit_autres |= Q(t__icontains=chiffres)
        membres = membres.annotate(
            t1=Replace('Tel1', Value(' '), Value('')), t2=Replace('Tel2', Value(' '), Value('')),
            t3=Replace('whatsapp', Value(' '), Value('')))
        crit_membres |= Q(t1__icontains=chiffres) | Q(t2__icontains=chiffres) | Q(t3__icontains=chiffres)

    for p in autres.filter(crit_autres).order_by('nom_complet_pie', '-pk')[:30]:
        ajouter(p.nom_pie, p.prenom_pie, p.nom_complet_pie, p.telephone_pie)
    for m in membres.filter(crit_membres).order_by('nom_complet')[:30]:
        nom, prenom = (m.nom or '').strip().upper(), (m.prenoms or '').strip().upper()
        complet = PersonneInscriteEngag.construire_nom_complet(nom, prenom) or cle(m.nom_complet)
        tels = [t for t in (m.Tel1, m.Tel2, m.whatsapp) if t and t != 'Aucun']
        ajouter(nom or complet, prenom, complet, tels[0] if tels else '')
    return trouves


@login_required(login_url='connexion')
@droit_requis('creer', '/finance/engagements/')
@require_POST
def engagement_versement_serie(request, pk):
    """Enregistre UN versement de la saisie en série : personne, date et montant. Une personne
    non inscrite (`nom_pie` envoyé sans `personne_id`) est inscrite en même temps.
    Le versement est déversé dans la trésorerie et le cumul de la personne est recalculé."""
    engagement = _engagement_de_saisie_ou_404(request, pk)
    erreurs = {}
    personne = None
    personne_id = request.POST.get('personne_id', '').strip()
    if personne_id.isdigit():
        personne = (engagement.personnes.select_related('engagement__type_entree')
                    .filter(pk=int(personne_id)).first())
    nouveau = not personne_id and 'nom_pie' in request.POST
    if personne is None and not nouveau:
        erreurs['personne'] = ["Choisissez une personne (par son nom complet ou son numéro) "
                               "ou ajoutez une personne non inscrite."]

    champ_date = forms.DateField(input_formats=['%d/%m/%Y', '%Y-%m-%d'])
    champ_montant = MontantField(max_digits=14, decimal_places=2)
    date_versement = montant = None
    try:
        date_versement = champ_date.clean(request.POST.get('date_versement', '').strip())
    except forms.ValidationError:
        erreurs['date_versement'] = ["Saisissez une date de versement valide."]
    try:
        montant = champ_montant.clean(request.POST.get('montant_verse', '').strip())
        if montant is None or montant <= 0:
            raise forms.ValidationError("Saisissez un montant versé supérieur à zéro.")
    except forms.ValidationError as e:
        erreurs['montant_verse'] = [m for m in e.messages]
    if personne is not None and montant is not None and 'montant_verse' not in erreurs:
        if montant > personne.reste_a_verser:
            erreurs['montant_verse'] = [
                f"Le versement dépasse le reste à verser par cette personne ({personne.reste_a_verser:,.0f}).".replace(',', ' ')]
    form = None
    if nouveau:
        # Mêmes contrôles que la fenêtre « Inscrire / Verser » (nom, téléphone, montant engagé, doublon).
        donnees = request.POST.copy()
        if not donnees.get('montant_pers_engag', '').strip():
            # Montant engagé laissé vide : la personne s'engage pour ce qu'elle verse.
            donnees['montant_pers_engag'] = donnees.get('montant_verse', '')
        form = PersonneEngagementPopupForm(donnees, engagement=engagement)
        if not form.is_valid():
            for champ, messages_champ in form.errors.items():
                if champ in erreurs or (champ == 'montant_pers_engag' and 'montant_verse' in erreurs):
                    continue
                libelle = form.fields[champ].label if champ in form.fields else ''
                erreurs[champ] = [f"{libelle} : {m}" if libelle else str(m) for m in messages_champ]
    if erreurs:
        return JsonResponse({'ok': False, 'erreurs': erreurs}, status=400)

    with transaction.atomic():
        if nouveau:
            d = form.cleaned_data
            personne = PersonneInscriteEngag(
                engagement=engagement, nom_pie=d['nom_pie'], prenom_pie=d['prenom_pie'],
                telephone_pie=d['telephone_pie'], montant_pers_engag=d['montant_pers_engag'])
            tracer_auteur(request, personne, creation=True)
            personne.save()
        versement = VersementPersonneEngag(personne=personne, date=date_versement, montant=montant)
        tracer_auteur(request, versement, creation=True)
        versement.save()          # déversé dans la trésorerie + cumul de la personne recalculé
    # `personne` est l'objet partagé avec le versement : son cumul est déjà à jour (pas de relecture).
    return JsonResponse({
        'ok': True, 'personne': _json_inscrit(personne),
        'versement': {'date': date_versement.strftime('%d/%m/%Y'), 'montant': str(montant.quantize(1))},
    })


# ---------------------------------------------------------------------
#  Suppressions (Admin église)
# ---------------------------------------------------------------------
def _personne_a_modifier_ou_404(request, pk):
    qs = PersonneInscriteEngag.objects.select_related('engagement')
    if request.user.is_superuser:
        return get_object_or_404(qs, pk=pk)
    return get_object_or_404(qs, pk=pk, engagement__eglise=eglise_connectee(request))


def _versement_a_modifier_ou_404(request, pk):
    qs = VersementPersonneEngag.objects.select_related('personne__engagement')
    if request.user.is_superuser:
        return get_object_or_404(qs, pk=pk)
    return get_object_or_404(
        qs, pk=pk, personne__engagement__eglise=eglise_connectee(request))


@login_required(login_url='connexion')
@droit_requis('supprimer', '/finance/engagements/')
def engagement_personne_delete(request, pk):
    personne = _personne_a_modifier_ou_404(request, pk)
    engagement = personne.engagement
    if request.method == 'POST':
        personne.delete()      # retire aussi ses versements de la trésorerie
        messages.success(request, "Personne retirée de l'engagement (ses versements sont retirés de la trésorerie).")
        return redirect('engagement_detail', pk=engagement.pk)
    return render(request, 'engagement_personne_confirm_delete.html', {
        'personne': personne, 'engagement': engagement, 'nb_versements': personne.versements.count(),
    })


@login_required(login_url='connexion')
@droit_requis('supprimer', '/finance/engagements/')
def engagement_versement_delete(request, pk):
    versement = _versement_a_modifier_ou_404(request, pk)
    personne = versement.personne
    engagement = personne.engagement
    if request.method == 'POST':
        versement.delete()      # retire aussi la ligne de trésorerie et recalcule le cumul
        messages.success(request, "Versement supprimé (retiré de la trésorerie, cumul recalculé).")
        return redirect('engagement_detail', pk=engagement.pk)
    return render(request, 'engagement_versement_confirm_delete.html', {
        'versement': versement, 'personne': personne, 'engagement': engagement,
    })
