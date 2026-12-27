# -*- coding: utf-8 -*-
"""
Module Finance : RÉSERVATION DE SALLES.

  CRUD            liste, fiche, création, modification, suppression
  Statut          valider / refuser / reporter une demande (boutons de la liste)
  États           1. planning des demandes d'une période (imprimable)
                  2. état financier des demandes accordées (imprimable)
  Récapitulatif   calendrier en barres colorées selon la nature du programme
  Disponibilité   contrôle instantané « Salle non disponible » (JSON, formulaire)

Règles métier : voir ReservationSalle (models.py) :
  - une salle déjà accordée ne peut plus l'être sur un créneau qui chevauche ;
  - une demande « Validée » ne peut plus être modifiée ni supprimée ;
  - la validation verse automatiquement le montant encaissé en entrée de trésorerie.

Droits (mêmes règles que la trésorerie) :
  - lecture, états, récapitulatif : Admin église, Utilisateur financier (leur
    église), Admin-financier (toutes les églises) ;
  - création : Admin église et Utilisateur financier (la demande reste « En
    attente » pour l'Utilisateur financier) ;
  - modifier / supprimer / valider / refuser / reporter : Admin église (et
    superutilisateur).
"""
import calendar
from collections import Counter, OrderedDict
from datetime import datetime, time, timedelta
from .utils import nombre_en_lettres
from .templatetags.finance_tags import monnaie
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db.models import Count, Min, Q, Sum
from django.db.models.functions import Lower
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_GET, require_POST

from AppInvite.couleurs_programme import couleur_nature, couleur_texte_pour, normaliser
from AppInvite.templatetags.reservation_tags import climatisation
from AppInvite.utils import nom_utilisateur_connecte, tracer_auteur

from .form import ReservationSalleForm
from .models import PrixlocationdeBase, ReservationSalle, Tresorerie
from .views import (
    _periode_depuis_requete, _periode_finance_par_defaut, a_le_droit, droit_requis,
    eglise_connectee, eglise_de_saisie, finance_access_required,
    is_admin_eglise, is_admin_financier, paginer, ROLES_FINANCE_EGLISE,
)

STATUTS = ReservationSalle.STATUTS
STATUTS_VALIDES = {valeur for valeur, _ in STATUTS}

MOIS_FR = ('janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet',
           'août', 'septembre', 'octobre', 'novembre', 'décembre')
JOURS_FR = ('lun', 'mar', 'mer', 'jeu', 'ven', 'sam', 'dim')

# Récapitulatif : longueur maximale de la période affichée (lisibilité du calendrier).
RECAP_JOURS_MAX = 92
RECAP_HAUTEUR_VOIE = 30      # px par ligne de réservations superposées
RECAP_LARGEUR_MIN = 0.7      # % : une réservation très courte reste visible
RECAP_SEUIL_COURT = 12.0     # % de la période : en dessous, le libellé sort de la barre


# ---------------------------------------------------------------- droits / périmètre

def reservations_visibles(request):
    """Réservations que le compte connecté peut voir : toutes les églises pour
    l'Admin-financier / superutilisateur, sinon uniquement celles de son église."""
    qs = ReservationSalle.objects.select_related('eglise', 'NomSalle')
    if is_admin_financier(request):
        return qs
    eglise = eglise_connectee(request)
    if not eglise:
        return qs.none()
    return qs.filter(eglise=eglise)


def _droit_reservations(request, action):
    """Droit du PROFIL connecté sur le sous-menu des réservations (grille « Droits par profil »)."""
    return a_le_droit(request, action, '/finance/reservations/')


def _peut_statuer(request):
    """Choisir / changer le statut d'une demande : profils ayant le droit « Modifier »
    sur les réservations (par défaut l'Admin église) et superutilisateur."""
    return _droit_reservations(request, 'modifier')


def _peut_creer(request):
    return _droit_reservations(request, 'creer')


def _reservation_a_gerer_ou_404(request, pk):
    """Réservation que le compte connecté peut modifier / supprimer / statuer."""
    if request.user.is_superuser:
        return get_object_or_404(ReservationSalle.objects.select_related('eglise', 'NomSalle'), pk=pk)
    return get_object_or_404(
        ReservationSalle.objects.select_related('eglise', 'NomSalle'),
        pk=pk, eglise=eglise_connectee(request),
    )


def _poser_validateur(request, reservation):
    """« Validé par » = compte qui valide (une seule fois, à la validation)."""
    if reservation.StatusDemande == ReservationSalle.STATUT_VALIDEE and reservation.ValiderPar in ('', 'Aucun'):
        reservation.ValiderPar = nom_utilisateur_connecte(request)[:100]


def _message_erreur(erreur):
    return ' '.join(erreur.messages)



# ------------------------------------------------------------------ période / filtres

def _debut_du_jour(jour):
    return timezone.make_aware(datetime.combine(jour, time.min))


def _periode_mois_courant(request):
    """Comme `_periode_depuis_requete`, avec le MOIS EN COURS par défaut au premier
    affichage (aucun paramètre de période dans l'URL)."""
    if 'date_debut' in request.GET or 'date_fin' in request.GET:
        return _periode_depuis_requete(request)
    aujourdhui = timezone.localdate()
    debut = aujourdhui.replace(day=1)
    fin = aujourdhui.replace(day=calendar.monthrange(aujourdhui.year, aujourdhui.month)[1])
    return debut.strftime('%d/%m/%Y'), fin.strftime('%d/%m/%Y'), debut, fin


def _filtrer_chevauchement(qs, debut, fin):
    """Demandes dont le programme chevauche la période [debut, fin] (dates incluses)."""
    if debut:
        qs = qs.filter(datefin_programme__gt=_debut_du_jour(debut))
    if fin:
        qs = qs.filter(datedebut_programme__lt=_debut_du_jour(fin + timedelta(days=1)))
    return qs


def _statut_demande(request):
    statut = request.GET.get('statut', '').strip()
    return statut if statut in STATUTS_VALIDES else ''


def _liste_salles(qs):
    """Noms de salles distincts (insensible à la casse), pour les filtres."""
    vus, salles = set(), []
    for nom in qs.order_by('NomSalle__NomSalle').values_list('NomSalle__NomSalle', flat=True).distinct():
        cle = normaliser(nom)
        if cle not in vus:
            vus.add(cle)
            salles.append(nom)
    return salles


def _filtrer_reservations(request, periode=None):
    """Filtres COMMUNS à la liste et aux états : recherche, statut, salle, période.
    Retourne (visibles, reservations, p)."""
    visibles = reservations_visibles(request)
    search = request.GET.get('search', '').strip()
    statut = _statut_demande(request)
    salle = ' '.join(request.GET.get('salle', '').split())
    if periode is None:
        periode = _periode_depuis_requete(request)
    date_debut_raw, date_fin_raw, date_debut, date_fin = periode

    qs = visibles
    if search:
        qs = qs.filter(
            Q(demandeur__icontains=search) | Q(NomSalle__NomSalle__icontains=search)
            | Q(NatureProgramme__icontains=search) | Q(observation__icontains=search)
        )
    if statut:
        qs = qs.filter(StatusDemande=statut)
    if salle:
        qs = qs.filter(NomSalle__NomSalle__iexact=salle)
    qs = _filtrer_chevauchement(qs, date_debut, date_fin)
    p = {
        'search': search, 'statut': statut, 'salle': salle,
        'date_debut': date_debut_raw, 'date_fin': date_fin_raw,
        'debut': date_debut, 'fin': date_fin,
    }
    return visibles, qs, p


def _filtres_txt(p):
    """Lignes de rappel des filtres (états imprimés)."""
    txt = [f"Période : du {p['date_debut'] or '…'} au {p['date_fin'] or '…'}"]
    if p.get('statut'):
        txt.append(f"Statut : {p['statut']}")
    if p.get('salle'):
        txt.append(f"Salle : {p['salle']}")
    if p.get('search'):
        txt.append(f"Recherche : {p['search']}")
    return txt


def _contexte_edition(request):
    return {
        'edite_le': timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
        'edite_par': request.user.get_full_name() or request.user.get_username(),
        'admin_financier': is_admin_financier(request),
        'query_string': request.GET.urlencode(),
    }


# ======================================================================== CRUD

@login_required(login_url='connexion')
def reservation_salle_list(request):
    visibles, qs, p = _filtrer_reservations(request)
    agg = qs.aggregate(
        nb=Count('pk'),
        nb_validees=Count('pk', filter=Q(StatusDemande=ReservationSalle.STATUT_VALIDEE)),
        nb_attente=Count('pk', filter=Q(StatusDemande=ReservationSalle.STATUT_EN_ATTENTE)),
        prix=Sum('PrixLocation', filter=Q(StatusDemande=ReservationSalle.STATUT_VALIDEE)),
        encaisse=Sum('TotalPaye', filter=Q(StatusDemande=ReservationSalle.STATUT_VALIDEE)),
        reste=Sum('reste_a_payer', filter=Q(StatusDemande=ReservationSalle.STATUT_VALIDEE)),
    )
    return render(request, 'reservation_salle_list.html', {
        'reservations': paginer(request, qs.order_by('-datedebut_programme', '-pk')),
        'stats': {k: (v or 0) for k, v in agg.items()},
        'statuts': STATUTS,
        'salles': _liste_salles(visibles),
        'search': p['search'], 'statut': p['statut'], 'salle': p['salle'],
        'date_debut': p['date_debut'], 'date_fin': p['date_fin'],
        'query_string': request.GET.urlencode(),
        'peut_creer': _peut_creer(request),
        'peut_statuer': _peut_statuer(request),
        'admin_financier': is_admin_financier(request),
    })


@login_required(login_url='connexion')

def reservation_salle_detail(request, pk):
    reservation = get_object_or_404(reservations_visibles(request), pk=pk)
    return render(request, 'reservation_salle_detail.html', {
        'r': reservation,
        'conflits': (reservation.reservations_en_conflit().select_related('eglise')
                     if reservation.StatusDemande in ReservationSalle.STATUTS_QUI_OCCUPENT else []),
        'statuts': STATUTS,
        'peut_statuer': _peut_statuer(request),
        'admin_financier': is_admin_financier(request),
    })


"""@login_required(login_url='connexion')
def reservation_salle_facture(request, pk):
    reservation = get_object_or_404(
        reservations_visibles(request).prefetch_related('options_selectionnees'), pk=pk,
        
         if reservation.StatusDemande == ReservationSalle.STATUT_VALIDEE:
            return {'numero_etat': "FAC-" + timezone.localdate().strftime('%Y%m%d') + "-" + str(reservation.pk)}
         else:
            return {'numero_etat': "PRO-" + timezone.localdate().strftime('%Y%m%d') + "-" + str(reservation.pk)}
        
    )
    return render(request, 'reservation_salle_facture.html', {'r': reservation})"""

@login_required(login_url='connexion')
def reservation_salle_facture(request, pk):
    reservation = get_object_or_404(
        reservations_visibles(request).prefetch_related('options_selectionnees'),
        pk=pk,
    )

    prefixe = "FAC" if reservation.StatusDemande == ReservationSalle.STATUT_VALIDEE else "PRO"
    date_ref = reservation.date_reservation if reservation.StatusDemande == ReservationSalle.STATUT_EN_ATTENTE else reservation.date_validation
    numero_etat = (f"{prefixe}-{date_ref:%Y%m%d}-{reservation.pk}" if date_ref
                   else f"{prefixe}-{timezone.localdate():%Y%m%d}-{reservation.pk}")
    
    climatisation_info ="Climatisée" if climatisation(reservation) == "Climatisation : Oui" else "Non climatisée"
    montant = int(round(reservation.PrixLocation or 0))
    MontantTotalettre = (
        f"Arrêtée la présente facture à la somme de {nombre_en_lettres(montant)} "
        f"({monnaie(montant)} F CFA TTC)."
    )

    return render(request, 'reservation_salle_facture.html', {
        'r': reservation,
        'numero_etat': numero_etat,
        'climatisation_info': climatisation_info,
        'MontantTotalettre': MontantTotalettre,
    })


def _rendre_formulaire(request, form, titre, reservation=None):
    return render(request, 'reservation_salle_form.html', {
        'form': form, 'title': titre, 'reservation': reservation,
        'peut_statuer': 'StatusDemande' in form.fields,
        'peut_voir_options': (
            is_admin_financier(request) or a_le_droit(request, 'lire', '/finance/prix-location/')
        ),
    })


@login_required(login_url='connexion')
@droit_requis('creer', '/finance/reservations/')
def reservation_salle_create(request):
    eglise = eglise_de_saisie(request)
    if eglise is None:
        # Un superutilisateur n'est rattaché à aucune église : la réservation en exige une.
        messages.error(request, "Connectez-vous avec un compte Financier pour saisir une réservation de salle.")
        return redirect('reservation_salle_list')
    peut_statuer = _peut_statuer(request)
    if request.method == 'POST':
        form = ReservationSalleForm(request.POST, request.FILES, eglise=eglise, peut_statuer=peut_statuer)
        if form.is_valid():
            reservation = form.save(commit=False)
            reservation.eglise = eglise
            tracer_auteur(request, reservation, creation=True)
            _poser_validateur(request, reservation)
            try:
                reservation.save()
            except ValidationError as erreur:   # course critique : la salle vient d'être accordée
                form.add_error(None, erreur)
            else:
                messages.success(request, "Demande de réservation enregistrée avec succès.")
                return redirect('reservation_salle_detail', pk=reservation.pk)
    else:
        form = ReservationSalleForm(eglise=eglise, peut_statuer=peut_statuer)
    return _rendre_formulaire(request, form, "Nouvelle demande de réservation de salle")


@login_required(login_url='connexion')
@droit_requis('modifier', '/finance/reservations/')
def reservation_salle_update(request, pk):
    reservation = _reservation_a_gerer_ou_404(request, pk)
    if reservation.est_validee:
        messages.error(request, ReservationSalle.MESSAGE_FIGEE)
        return redirect('reservation_salle_detail', pk=reservation.pk)
    if request.method == 'POST':
        form = ReservationSalleForm(request.POST, request.FILES, instance=reservation,
                                    eglise=reservation.eglise, peut_statuer=True)
        if form.is_valid():
            modifiee = form.save(commit=False)
            tracer_auteur(request, modifiee, creation=False)
            _poser_validateur(request, modifiee)
            try:
                modifiee.save()
            except ValidationError as erreur:
                form.add_error(None, erreur)
            else:
                messages.success(request, "Demande de réservation mise à jour avec succès.")
                return redirect('reservation_salle_detail', pk=modifiee.pk)
    else:
        form = ReservationSalleForm(instance=reservation, eglise=reservation.eglise, peut_statuer=True)
    return _rendre_formulaire(request, form, "Modifier la demande de réservation", reservation)


@login_required(login_url='connexion')
@droit_requis('supprimer', '/finance/reservations/')
def reservation_salle_delete(request, pk):
    reservation = _reservation_a_gerer_ou_404(request, pk)
    if reservation.est_validee:
        messages.error(request, ReservationSalle.MESSAGE_FIGEE)
        return redirect('reservation_salle_detail', pk=reservation.pk)
    if request.method == 'POST':
        reservation.delete()
        messages.success(request, "Demande de réservation supprimée avec succès.")
        return redirect('reservation_salle_list')
    return render(request, 'reservation_salle_confirm_delete.html', {'r': reservation})


@login_required(login_url='connexion')
@droit_requis('modifier', '/finance/reservations/')
@require_POST
def reservation_salle_statut(request, pk):
    
    reservation = _reservation_a_gerer_ou_404(request, pk)
    nouveau = request.POST.get('statut', '')
    retour = 'reservation_salle_list' if request.POST.get('retour') == 'liste' else None
    cible = (lambda: redirect(retour)) if retour else (lambda: redirect('reservation_salle_detail', pk=reservation.pk))
    if nouveau not in STATUTS_VALIDES:
        messages.error(request, "Statut inconnu.")
        return cible()
    if reservation.est_validee:
        messages.error(request, ReservationSalle.MESSAGE_FIGEE)
        return cible()
    reservation.StatusDemande = nouveau
    reservation._garder_prix = True   # valider/refuser ne doit pas changer le montant déjà enregistré
    tracer_auteur(request, reservation, creation=False)
    _poser_validateur(request, reservation)
    try:
        reservation.save()
    except ValidationError as erreur:
        messages.error(request, _message_erreur(erreur))
    else:
        if reservation.est_validee:
            if reservation.mouvement_id:
                messages.success(
                    request,
                    f"Demande validée : {reservation.TotalPaye:,.0f} FCFA ajoutés à la trésorerie "
                    f"(mouvement n° {reservation.mouvement_id}).".replace(',', ' '))
            else:
                messages.success(request, "Demande validée (aucun montant encaissé : rien n'a été ajouté à la trésorerie).")
        else:
            messages.success(request, f"Demande passée au statut « {nouveau} ».")
    return cible()


@login_required(login_url='connexion')
@droit_requis('lire', '/finance/reservations/')
@require_GET
def reservation_salle_disponibilite(request):
    """Contrôle instantané (formulaire) : la salle est-elle déjà accordée sur ce créneau ?"""
    pk = request.GET.get('pk', '')
    reservation_existante = None
    if pk.isdigit():
        reservation_existante = reservations_visibles(request).filter(pk=int(pk)).first()
    eglise = reservation_existante.eglise if reservation_existante else eglise_de_saisie(request)
    base_id = request.GET.get('base', '')
    debut = parse_datetime(request.GET.get('debut', '') or '')
    fin = parse_datetime(request.GET.get('fin', '') or '')
    base = (PrixlocationdeBase.objects.filter(pk=int(base_id), eglise=eglise).first()
            if (base_id.isdigit() and eglise) else None)
    if not (eglise and base and debut and fin) or fin <= debut:
        return JsonResponse({'verifiable': False})
    tz = timezone.get_current_timezone()
    debut = timezone.make_aware(debut, tz) if timezone.is_naive(debut) else debut
    fin = timezone.make_aware(fin, tz) if timezone.is_naive(fin) else fin
    test = ReservationSalle(
        eglise=eglise, NomSalle=base, datedebut_programme=debut, datefin_programme=fin,
        StatusDemande=ReservationSalle.STATUT_EN_ATTENTE,
    )
    if reservation_existante:
        test.pk = reservation_existante.pk
    try:
        test.verifier_disponibilite()
    except ValidationError as erreur:
        return JsonResponse({'verifiable': True, 'disponible': False, 'message': _message_erreur(erreur)})
    return JsonResponse({'verifiable': True, 'disponible': True, 'message': "Salle disponible sur ce créneau."})


# ===================================================== 1. ÉTAT : PLANNING DES DEMANDES

@login_required(login_url='connexion')

def reservation_salle_planning_etat(request):
    """État imprimable de la PLANIFICATION des demandes d'une période : toutes les
    demandes dont le programme chevauche la période, jour par jour, avec leur
    statut. Mêmes filtres que la liste (période : mois en cours par défaut)."""
    _, qs, p = _filtrer_reservations(request, periode=_periode_mois_courant(request))
    reservations = list(qs.order_by('datedebut_programme', 'NomSalle__NomSalle', 'pk'))

    # Regroupement par jour de début du programme.
    jours = OrderedDict()
    for r in reservations:
        jour = timezone.localtime(r.datedebut_programme).date()
        jours.setdefault(jour, []).append(r)
    jours = [{'date': j, 'jour_nom': JOURS_FR[j.weekday()], 'demandes': lst} for j, lst in jours.items()]

    compteur = Counter(r.StatusDemande for r in reservations)
    par_statut = [{'statut': libelle, 'nb': compteur.get(valeur, 0)} for valeur, libelle in STATUTS]

    par_salle = OrderedDict()
    for r in reservations:
        cle = normaliser(r.nom_salle)
        ligne = par_salle.setdefault(cle, {'salle': r.nom_salle, 'nb': 0, 'validees': 0})
        ligne['nb'] += 1
        ligne['validees'] += int(r.est_validee)

    contexte = {
        'jours': jours,
        'nb_demandes': len(reservations),
        'par_statut': par_statut,
        'par_salle': sorted(par_salle.values(), key=lambda x: (-x['nb'], x['salle'])),
        'filtres_txt': _filtres_txt(p),
        'date_debut': p['date_debut'], 'date_fin': p['date_fin'],
        'statut': p['statut'], 'salle': p['salle'], 'search': p['search'],
        'statuts': STATUTS,
        'numero_etat': "RES-" + timezone.localdate().strftime('%Y%m%d'),
    }
    contexte.update(_contexte_edition(request))
    return render(request, 'reservation_salle_planning_etat.html', contexte)


# ============================================ 2. ÉTAT : FINANCES DES DEMANDES ACCORDÉES

@login_required(login_url='connexion')

def reservation_salle_financier_etat(request):
    """État FINANCIER imprimable des demandes ACCORDÉES (« Validée »).

    La période porte sur la DATE DE VALIDATION, qui est aussi la date de la ligne
    de trésorerie générée : les totaux de cet état se retrouvent donc tels quels
    dans la trésorerie (type d'entrée « Location de salle »). Par défaut : du
    01/01 de l'année en cours à aujourd'hui, comme la trésorerie."""
    visibles = reservations_visibles(request).filter(StatusDemande=ReservationSalle.STATUT_VALIDEE)
    date_debut_raw, date_fin_raw, date_debut, date_fin = _periode_finance_par_defaut(request)
    salle = ' '.join(request.GET.get('salle', '').split())
    nature = request.GET.get('nature', '').strip()
    search = request.GET.get('search', '').strip()

    qs = visibles
    if date_debut:
        qs = qs.filter(date_validation__gte=date_debut)
    if date_fin:
        qs = qs.filter(date_validation__lte=date_fin)
    if salle:
        qs = qs.filter(NomSalle__NomSalle__iexact=salle)
    if nature:
        qs = qs.filter(NatureProgramme__iexact=nature)
    if search:
        qs = qs.filter(Q(demandeur__icontains=search) | Q(NomSalle__NomSalle__icontains=search)
                       | Q(NatureProgramme__icontains=search))

    lignes = list(qs.select_related('mouvement').order_by('date_validation', 'pk'))
    totaux = qs.aggregate(prix=Sum('PrixLocation'), avance=Sum('AvanceVerse'),
                          total=Sum('TotalPaye'), reste=Sum('reste_a_payer'))
    totaux = {k: (v or 0) for k, v in totaux.items()}

    def _recap(champ):
        cle = champ.replace('__', '_') + '_cle'   # un alias d'annotation ne peut pas contenir « __ »
        lignes_recap = (qs.order_by().annotate(**{cle: Lower(champ)}).values(cle)
                        .annotate(libelle=Min(champ), nb=Count('pk'), prix=Sum('PrixLocation'),
                                  total=Sum('TotalPaye'), reste=Sum('reste_a_payer'))
                        .order_by('-total', 'libelle'))
        return list(lignes_recap)

    # Rapprochement avec la trésorerie : lignes générées par ces demandes.
    tresorerie = Tresorerie.objects.filter(reservation_salle__in=qs).aggregate(
        total=Sum('entree'), nb=Count('pk'))
    entrees_tresorerie = tresorerie['total'] or 0

    contexte = {
        'lignes': lignes,
        'nb_demandes': len(lignes),
        'totaux': totaux,
        'recap_natures': _recap('NatureProgramme'),
        'recap_salles': _recap('NomSalle__NomSalle'),
        'entrees_tresorerie': entrees_tresorerie,
        'nb_mouvements_tresorerie': tresorerie['nb'],
        'conforme': entrees_tresorerie == totaux['total'],
        'filtres_txt': _filtres_txt({
            'date_debut': date_debut_raw, 'date_fin': date_fin_raw,
            'salle': salle, 'search': search,
        }) + ([f"Nature : {nature}"] if nature else []),
        'date_debut': date_debut_raw, 'date_fin': date_fin_raw,
        'salle': salle, 'nature': nature, 'search': search,
        'numero_etat': "RESF-" + timezone.localdate().strftime('%Y%m%d'),
    }
    contexte.update(_contexte_edition(request))
    return render(request, 'reservation_salle_financier_etat.html', contexte)


# ================================== 3. INTERFACE RÉCAPITULATIVE (barres en couleur)

RECAP_MODES = (
    ('actives', "En attente + validées"),
    ('validees', "Validées seulement"),
    ('attente', "En attente seulement"),
    ('toutes', "Toutes (y compris refusées / reportées)"),
)


def _periode_recap(request):
    """Période du calendrier : mois en cours par défaut ; bornes incohérentes
    corrigées ; longueur plafonnée (RECAP_JOURS_MAX jours). Retourne
    (debut, fin, avertissement)."""
    _, _, debut, fin = _periode_mois_courant(request)
    avertissement = ''
    aujourdhui = timezone.localdate()
    if debut is None and fin is None:
        debut = aujourdhui.replace(day=1)
        fin = aujourdhui.replace(day=calendar.monthrange(aujourdhui.year, aujourdhui.month)[1])
    elif debut is None:
        debut = fin - timedelta(days=29)
    elif fin is None:
        fin = debut + timedelta(days=29)
    if fin < debut:
        debut, fin = fin, debut
    if (fin - debut).days + 1 > RECAP_JOURS_MAX:
        fin = debut + timedelta(days=RECAP_JOURS_MAX - 1)
        avertissement = (f"Période limitée à {RECAP_JOURS_MAX} jours pour rester lisible : "
                         f"affichage du {debut.strftime('%d/%m/%Y')} au {fin.strftime('%d/%m/%Y')}.")
    return debut, fin, avertissement


def _decaler_periode(debut, fin, sens):
    """Période précédente (sens=-1) ou suivante (+1) : un mois entier si la période
    est un mois civil complet, sinon la même durée."""
    dernier = calendar.monthrange(fin.year, fin.month)[1]
    if debut.day == 1 and debut.year == fin.year and debut.month == fin.month and fin.day == dernier:
        mois = debut.month - 1 + sens
        annee, mois = debut.year + mois // 12, mois % 12 + 1
        nouveau = debut.replace(year=annee, month=mois, day=1)
        return nouveau, nouveau.replace(day=calendar.monthrange(annee, mois)[1])
    duree = (fin - debut).days + 1
    return debut + timedelta(days=sens * duree), fin + timedelta(days=sens * duree)


def _jours_et_mois(debut, fin):
    aujourdhui = timezone.localdate()
    jours, mois = [], []
    jour = debut
    while jour <= fin:
        jours.append({
            'date': jour, 'num': jour.day, 'nom': JOURS_FR[jour.weekday()],
            'weekend': jour.weekday() >= 5, 'aujourdhui': jour == aujourdhui,
            'debut_mois': jour.day == 1 and jour != debut,
        })
        etiquette = f"{MOIS_FR[jour.month - 1].capitalize()} {jour.year}"
        if mois and mois[-1]['label'] == etiquette:
            mois[-1]['n'] += 1
        else:
            mois.append({'label': etiquette, 'n': 1})
        jour += timedelta(days=1)
    return jours, mois


def _barre(r, debut_p, fin_p, total_secondes):
    """Géométrie (en %) d'une réservation dans la période affichée."""
    d = timezone.localtime(r.datedebut_programme)
    f = timezone.localtime(r.datefin_programme)
    visible_d, visible_f = max(d, debut_p), min(f, fin_p)
    gauche = (visible_d - debut_p).total_seconds() / total_secondes * 100
    largeur = max((visible_f - visible_d).total_seconds() / total_secondes * 100, RECAP_LARGEUR_MIN)
    fond = couleur_nature(r.NatureProgramme)
    return {
        'r': r, 'debut': d, 'fin': f,
        'gauche_css': f"{gauche:.3f}%", 'largeur_css': f"{largeur:.3f}%",
        'fond': fond, 'texte': couleur_texte_pour(fond),
        'coupe_gauche': d < debut_p, 'coupe_droite': f > fin_p,
        'court': largeur < RECAP_SEUIL_COURT,   # texte affiché à côté de la barre
        '_d': visible_d, '_f': visible_f,
    }


def _repartir_en_voies(barres):
    """Empile les réservations qui se chevauchent (même salle) sur des voies
    distinctes. Retourne le nombre de voies."""
    fins = []
    for b in sorted(barres, key=lambda x: (x['_d'], x['_f'])):
        for i, fin_voie in enumerate(fins):
            if fin_voie <= b['_d']:
                b['voie'] = i
                fins[i] = b['_f']
                break
        else:
            b['voie'] = len(fins)
            fins.append(b['_f'])
        b['haut_css'] = f"{b['voie'] * RECAP_HAUTEUR_VOIE + 4}px"
    return max(len(fins), 1)


@login_required(login_url='connexion')

def reservation_salle_recap(request):
    """Interface récapitulative : une ligne par salle, une barre par demande, la
    COULEUR de la barre dépend de la NATURE du programme (légende fournie) et son
    style du statut (pleine = validée, hachurée = en attente, contour = reportée)."""
    visibles = reservations_visibles(request)
    debut, fin, avertissement = _periode_recap(request)
    mode = request.GET.get('mode', 'actives')
    if mode not in dict(RECAP_MODES):
        mode = 'actives'
    salle_filtre = ' '.join(request.GET.get('salle', '').split())

    qs = _filtrer_chevauchement(visibles, debut, fin)
    if mode == 'actives':
        qs = qs.filter(StatusDemande__in=ReservationSalle.STATUTS_QUI_OCCUPENT)
    elif mode == 'validees':
        qs = qs.filter(StatusDemande=ReservationSalle.STATUT_VALIDEE)
    elif mode == 'attente':
        qs = qs.filter(StatusDemande=ReservationSalle.STATUT_EN_ATTENTE)
    if salle_filtre:
        qs = qs.filter(NomSalle__NomSalle__iexact=salle_filtre)
    reservations = list(qs.order_by('datedebut_programme', 'NomSalle__NomSalle', 'pk'))

    debut_p = _debut_du_jour(debut)
    fin_p = _debut_du_jour(fin + timedelta(days=1))
    total_secondes = (fin_p - debut_p).total_seconds()

    # Une ligne par salle (insensible à la casse / aux accents), triées par nom.
    salles = OrderedDict()
    for r in reservations:
        salles.setdefault(normaliser(r.nom_salle), {'salle': r.nom_salle, 'barres': []})['barres'].append(
            _barre(r, debut_p, fin_p, total_secondes))
    lignes = []
    for cle in sorted(salles, key=lambda c: salles[c]['salle'].lower()):
        entree = salles[cle]
        voies = _repartir_en_voies(entree['barres'])
        lignes.append({
            'salle': entree['salle'], 'barres': entree['barres'], 'nb': len(entree['barres']),
            'hauteur_css': f"{voies * RECAP_HAUTEUR_VOIE + 8}px",
        })

    # Légende : une couleur par nature présente.
    natures = OrderedDict()
    for r in reservations:
        cle = normaliser(r.NatureProgramme)
        n = natures.setdefault(cle, {'nature': r.NatureProgramme, 'nb': 0, 'fond': couleur_nature(r.NatureProgramme)})
        n['nb'] += 1
    for n in natures.values():
        n['texte'] = couleur_texte_pour(n['fond'])
    legende = sorted(natures.values(), key=lambda n: (-n['nb'], n['nature'].lower()))

    compteur = Counter(r.StatusDemande for r in reservations)
    validees = [r for r in reservations if r.est_validee]
    jours, mois = _jours_et_mois(debut, fin)
    prec = _decaler_periode(debut, fin, -1)
    suiv = _decaler_periode(debut, fin, +1)
    return render(request, 'reservation_salle_recap.html', {
        'jours': jours, 'mois': mois, 'nb_jours': len(jours),
        'lignes': lignes, 'legende': legende,
        'reservations': reservations,
        'stats': {
            'nb': len(reservations), 'validees': compteur.get(ReservationSalle.STATUT_VALIDEE, 0),
            'attente': compteur.get(ReservationSalle.STATUT_EN_ATTENTE, 0),
            'refusees': compteur.get(ReservationSalle.STATUT_REFUSEE, 0),
            'reportees': compteur.get(ReservationSalle.STATUT_REPORTEE, 0),
            'salles': len(lignes),
            'prix': sum(r.PrixLocation for r in validees),
            'encaisse': sum(r.TotalPaye for r in validees),
            'reste': sum(r.reste_a_payer for r in validees),
        },
        'date_debut': debut.strftime('%d/%m/%Y'), 'date_fin': fin.strftime('%d/%m/%Y'),
        'avertissement': avertissement,
        'prec': (prec[0].strftime('%d/%m/%Y'), prec[1].strftime('%d/%m/%Y')),
        'suiv': (suiv[0].strftime('%d/%m/%Y'), suiv[1].strftime('%d/%m/%Y')),
        'mode': mode, 'modes': RECAP_MODES,
        'salle': salle_filtre, 'salles': _liste_salles(visibles),
        'admin_financier': is_admin_financier(request),
        'peut_creer': _peut_creer(request),
    })
