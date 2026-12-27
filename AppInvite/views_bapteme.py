# -*- coding: utf-8 -*-
"""
Baptême : structure PÈRE / FILS (même principe que le cours de baptême).

  PÈRE : le baptême (libellé, dates, pasteur, responsable, lieu, officiant, statut)
         -> SessionBapteme
  FILS : chaque invité inscrit au cours de baptême qui est baptisé à cette occasion
         -> Baptise (ligne de détail, comme une facture)

Règle automatique : dès qu'un invité est enregistré comme baptisé, il est inscrit
au cours de discipolat. Le cours de discipolat est créé automatiquement avec le
libellé « Session des baptisés de <libellé du cours de baptême> » ; ses autres
informations d'en-tête (dates, pasteur, responsable...) se complètent ensuite
depuis la page Discipolat.

"""
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Prefetch, Q
from django.db.models.deletion import ProtectedError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from AppInvite.utils import tracer_auteur

from .form import SessionBaptemeForm
from .models import (
    Baptise, CoursBapteme, Discipolat, SessionBapteme, SessionCoursBapteme, SessionDiscipolat,
    synchroniser_date_bapteme,
)
from .views import (
    _copier_champs_invite, donnees_de_eglise, eglise_de_saisie, objet_de_eglise, paginer, verrou_session,
)
from .views_sessions import (
    LIMITE_RECHERCHE, donnees_liste_etat, _abrege_valide, _date_fr, _effectifs_sexe, _ids_post, _infos_membres,
    _nom, _noms_eglises, _sexe_libelle,
)

CFG = {
    'titre': 'Baptême', 'icone': 'fas fa-praying-hands',
    'libelle_source': 'invités inscrits au cours de baptême',
    'libelle_ligne': 'Baptisés de ce baptême',
    'code': 'BP', 'titre_etat': 'ÉTAT DU BAPTÊME',
}
URLS = {k: f"baptise_{k}" for k in ('list', 'create', 'detail', 'update', 'delete', 'imprimer', 'excel')}

PREFIXE_LIBELLE_DISCIPOLAT = "Discipolat : "


def _vide(valeur):
    """La règle « Aucun » enregistre « Aucun » pour un champ vide : on l'affiche vide."""
    return '' if (valeur or '').strip().lower() in ('', 'aucun', 'none') else valeur


def _libelle_cours(personne):
    """Libellé du cours de baptême suivi (personne = CoursBapteme ou Baptise)."""
    cours = personne if isinstance(personne, CoursBapteme) else personne.cours_bapteme
    return cours.session_cours.libelle if cours.session_cours_id else ''


def _ligne_ctx(personne, certificat=''):
    return {
        'id': personne.pk, 'nom_complet': _nom(personne), 'date_nais': _date_fr(personne.date_nais),'sexe': _sexe_libelle(personne),'telephone': _vide(personne.telephone_inv),
        'cours': _libelle_cours(personne), 'certificat': certificat,
        # Jour du baptême (vide tant que la personne n'est pas encore baptisée)
        'date_bapteme': _date_fr(getattr(personne, 'date_bapteme', None)),
    }


def _lignes_existantes(session):
    if session is None:
        return []
    inscrits = session.inscrits.select_related('cours_bapteme__session_cours').order_by('nom_inv', 'prenoms_inv')
    return [_ligne_ctx(b, _vide(b.numero_certificat)) for b in inscrits]


def _lignes_depuis_post(request, session, ids):
    """Reconstitue les lignes quand le formulaire est ré-affiché après une erreur."""
    existantes = {b.pk: b for b in session.inscrits.select_related('cours_bapteme__session_cours')} if session else {}
    sources = {
        c.pk: c for c in donnees_de_eglise(
            CoursBapteme.objects.filter(pk__in=ids).select_related('session_cours'), request)
    }
    lignes = []
    for pk in ids:
        personne = existantes.get(pk) or sources.get(pk)
        if personne is not None:
            lignes.append(_ligne_ctx(personne, request.POST.get(f'certif_{pk}', '').strip()))
    return lignes


# ---------------------------------------------------------------------
#  Inscription automatique au discipolat
# ---------------------------------------------------------------------
def _session_discipolat_auto(request, baptise, cours_libelle, jour, cache=None):
    """Trouve (ou crée) le cours de discipolat « Session des baptisés de <cours> ».

    `cache` (dict facultatif) évite de rechercher la même session pour chaque
    baptisé quand on traite tout un cours en une fois."""
    libelle = f"{PREFIXE_LIBELLE_DISCIPOLAT} {cours_libelle}"[:150]
    cle = (baptise.eglise_id, libelle)
    if cache is not None and cle in cache:
        return cache[cle], False
    session = SessionDiscipolat.objects.filter(eglise_id=baptise.eglise_id, libelle=libelle).first()
    if session is not None:
        if cache is not None:
            cache[cle] = session
        return session, False
    session = SessionDiscipolat(
        eglise_id=baptise.eglise_id, libelle=libelle,
        # En-tête minimal : à compléter ensuite depuis la page Discipolat.
        date_debut=jour, date_fin=jour,
        pasteur_departement='Aucun', responsable_cours='Aucun', statut='PLANIFIE',
    )
    tracer_auteur(request, session, creation=True)
    session.save()
    if cache is not None:
        cache[cle] = session
    return session, True


def _inscrire_discipolat(request, session_bapteme, baptise, cours, deja=None, cache_sessions=None):
    """Inscrit le baptisé au cours de discipolat (sans doublon).

    Performance : `deja` (set des identifiants de baptisés déjà inscrits au
    discipolat, chargé en une seule requête par l'appelant) remplace une
    requête « exists() » par baptisé ; `cache_sessions` mémorise les sessions
    de discipolat déjà trouvées. Sans ces arguments, le comportement d'origine
    (une requête par baptisé) est conservé."""
    if deja is not None:
        if baptise.pk in deja:
            return None, False
    elif Discipolat.objects.filter(baptise=baptise).exists():
        return None, False
    cours_libelle = cours.session_cours.libelle if cours.session_cours_id else session_bapteme.libelle
    jour = baptise.date_bapteme or session_bapteme.date_debut
    session_d, cree = _session_discipolat_auto(request, baptise, cours_libelle, jour, cache_sessions)
    ligne = Discipolat()
    _copier_champs_invite(ligne, baptise)
    ligne.baptise = baptise
    ligne.session_discipolat = session_d
    ligne.statut = 'EN_COURS'
    ligne.date_inscription = jour
    tracer_auteur(request, ligne, creation=True)
    ligne.save()
    if deja is not None:
        deja.add(baptise.pk)
    return session_d, cree


def _assurer_discipolat(request, session):
    """Garantit que CHAQUE baptisé du baptême est inscrit au discipolat (sans doublon).
    Rattrape aussi les baptisés enregistrés avant la règle automatique ou lors
    d'une modification du baptême. Retourne (sessions_creees, nb_inscrits).

    Les baptisés déjà inscrits sont repérés en UNE requête (et non une par baptisé)."""
    sessions_creees, nb = [], 0
    inscrits = list(session.inscrits.select_related('cours_bapteme__session_cours'))
    if not inscrits:
        return sessions_creees, nb
    deja = set(Discipolat.objects.filter(
        baptise_id__in=[b.pk for b in inscrits]).values_list('baptise_id', flat=True))
    cache_sessions = {}
    for baptise in inscrits:
        session_d, cree = _inscrire_discipolat(
            request, session, baptise, baptise.cours_bapteme, deja, cache_sessions)
        if session_d is not None:
            nb += 1
            if cree:
                sessions_creees.append(session_d.libelle)
    return sessions_creees, nb


# ---------------------------------------------------------------------
#  Cours de baptême « Terminé » => les inscrits sont considérés baptisés
#  ET inscrits directement au discipolat (pour les affectations aux ministères)
# ---------------------------------------------------------------------
PREFIXE_LIBELLE_BAPTEME = "Baptême : "


def _session_bapteme_auto(request, cours, jour):
    """Trouve (ou crée) le baptême « Baptême issu de <cours> » qui regroupe les
    baptisés d'un cours de baptême terminé. Son en-tête reprend celui du cours
    (pasteur, responsable) ; lieu et officiant se complètent ensuite depuis la
    page Baptêmes."""
    libelle = f"{PREFIXE_LIBELLE_BAPTEME} {cours.libelle}"[:150]
    session = SessionBapteme.objects.filter(eglise_id=cours.eglise_id, libelle=libelle).first()
    if session is not None:
        return session, False
    session = SessionBapteme(
        eglise_id=cours.eglise_id, libelle=libelle, date_debut=jour, date_fin=jour,
        pasteur_departement=cours.pasteur_departement, responsable_cours=cours.responsable_cours,
        statut='EN_COURS', lieu_bapteme='Aucun', officiant='Aucun',  # reste modifiable jusqu'au statut « Terminé »
    )
    tracer_auteur(request, session, creation=True)
    session.save()
    return session, True


def promouvoir_cours_termine(request, cours):
    """Règle métier : quand un cours de baptême est « Terminé », chaque inscrit
    au statut « Terminé » (les « Abandonné » restent à part) est considéré
    comme baptisé. Il est :
      1. enregistré dans Baptise (rattaché au baptême « Baptême issu de <cours> ») ;
      2. inscrit directement au discipolat (cours « Session des baptisés de <cours> »),
         ce qui permet ensuite de l'affecter à un ministère.
    Sans doublon : peut être rappelée à chaque enregistrement du cours (elle
    rattrape aussi un inscrit passé de « Abandonné » à « Terminé » plus tard).
    Retourne (nb_nouveaux_baptises, nb_nouvelles_inscriptions_discipolat).

    Performance : les baptisés et discipolats existants sont chargés en 2 requêtes
    avant la boucle ; si tout est déjà en place, la fonction s'arrête là (aucune
    transaction, aucune requête par inscrit)."""
    if cours.statut != 'TERMINE':
        return 0, 0
    jour = cours.date_fin or cours.date_debut
    lignes = list(cours.inscrits.filter(statut='TERMINE').select_related('session_cours'))
    if not lignes:
        return 0, 0
    pks = [ligne.pk for ligne in lignes]
    baptises = {b.pk: b for b in Baptise.objects.filter(pk__in=pks).select_related('session_bapteme')}
    deja = set(Discipolat.objects.filter(baptise_id__in=pks).values_list('baptise_id', flat=True))

    # Chemin rapide : tout le monde est déjà baptisé, rattaché à un baptême et inscrit au discipolat.
    if all(pk in baptises and baptises[pk].session_bapteme_id is not None and pk in deja for pk in pks):
        return 0, 0

    nb_baptises = nb_discipolat = 0
    session_b = None
    cache_sessions = {}
    with transaction.atomic():
        for ligne in lignes:
            baptise = baptises.get(ligne.pk)
            if baptise is None:
                if session_b is None:
                    session_b, _ = _session_bapteme_auto(request, cours, jour)
                baptise = Baptise()
                _copier_champs_invite(baptise, ligne)
                baptise.cours_bapteme = ligne
                baptise.session_bapteme = session_b
                baptise.eglise_id = cours.eglise_id or ligne.eglise_id
                baptise.deja_baptise = True
                baptise.date_bapteme = jour
                baptise.lieu_bapteme = session_b.lieu_bapteme
                baptise.officiant = session_b.officiant
                baptise.numero_certificat = 'Aucun'
                tracer_auteur(request, baptise, creation=True)
                baptise.save()
                nb_baptises += 1
            elif baptise.session_bapteme_id is None:
                if session_b is None:
                    session_b, _ = _session_bapteme_auto(request, cours, jour)
                Baptise.objects.filter(pk=baptise.pk).update(session_bapteme=session_b)
                baptise.session_bapteme = session_b
            session_d, _ = _inscrire_discipolat(
                request, baptise.session_bapteme or session_b, baptise, ligne, deja, cache_sessions)
            if session_d is not None:
                nb_discipolat += 1
    return nb_baptises, nb_discipolat


def _retirer_baptise(baptise):
    """Retire un baptisé du baptême. Son inscription au discipolat est retirée
    aussi tant qu'elle est « En cours » ; sinon (discipolat terminé / déclaré
    membre) le retrait est refusé (ProtectedError)."""
    with transaction.atomic():
        for d in Discipolat.objects.filter(baptise=baptise, statut='EN_COURS', declare_membre=False):
            d.delete(keep_parents=True)
        # keep_parents : on retire seulement l'étape « baptisé », jamais la fiche Invité
        baptise.delete(keep_parents=True)


def _synchroniser(request, session, ids):
    """Aligne les baptisés en base sur les lignes du formulaire : suppression
    des lignes retirées, mise à jour des lignes conservées, création des
    nouvelles (avec inscription automatique au discipolat).
    Retourne (avertissements, discipolats_crees, nb_inscrits_discipolat)."""
    avertissements = []
    sessions_creees = []
    nb_discipolat = 0
    actuelles = {b.pk: b for b in session.inscrits.all()}

    for pk, baptise in actuelles.items():
        if pk in ids:
            continue
        try:
            _retirer_baptise(baptise)
        except ProtectedError:
            avertissements.append(
                f"« {_nom(baptise)} » n'a pas pu être retiré : son discipolat est déjà terminé ou l'a déclaré membre.")

    # Les informations du baptême se répercutent sur chaque baptisé.
    commun = {'date_bapteme': session.date_debut}
    if _vide(session.lieu_bapteme):
        commun['lieu_bapteme'] = session.lieu_bapteme
    if _vide(session.officiant):
        commun['officiant'] = session.officiant

    for pk in ids:
        if pk in actuelles:
            maj = dict(commun)
            maj['numero_certificat'] = request.POST.get(f'certif_{pk}', '').strip() or 'Aucun'
            Baptise.objects.filter(pk=pk).update(**maj)
    # .update() ne déclenche pas de signal : la date du jour de baptême est donc
    # recopiée explicitement dans la fiche membre de chaque baptisé conservé.
    for baptise in Baptise.objects.filter(pk__in=[pk for pk in ids if pk in actuelles]):
        synchroniser_date_bapteme(baptise)

    nouveaux = [pk for pk in ids if pk not in actuelles]
    if nouveaux:
        sources = {
            c.pk: c for c in donnees_de_eglise(
                CoursBapteme.objects.filter(pk__in=nouveaux).select_related('session_cours'), request)
        }
        deja = set(Baptise.objects.filter(pk__in=nouveaux).values_list('pk', flat=True))
        for pk in nouveaux:
            source = sources.get(pk)
            if source is None:
                avertissements.append(
                    f"Personne introuvable (ID {pk}) ou non inscrite au cours de baptême : ligne ignorée.")
                continue
            if pk in deja:
                avertissements.append(f"« {_nom(source)} » est déjà baptisé(e) : ligne ignorée (pas de doublon).")
                continue
            if session.eglise_id is None and source.eglise_id:
                # superutilisateur : le baptême prend l'église de ses baptisés
                session.eglise_id = source.eglise_id
                session.save(update_fields=['eglise'])
            baptise = Baptise()
            _copier_champs_invite(baptise, source)
            baptise.cours_bapteme = source
            baptise.session_bapteme = session
            baptise.eglise_id = session.eglise_id or source.eglise_id
            baptise.deja_baptise = True
            baptise.date_bapteme = session.date_debut
            baptise.lieu_bapteme = session.lieu_bapteme
            baptise.officiant = session.officiant
            baptise.numero_certificat = request.POST.get(f'certif_{pk}', '').strip() or 'Aucun'
            tracer_auteur(request, baptise, creation=True)
            baptise.save()
    # Règle métier : baptisé enregistré => inscrit automatiquement au discipolat
    # (nouveaux baptisés ET baptisés déjà présents qui n'y seraient pas encore).
    sessions_creees, nb_discipolat = _assurer_discipolat(request, session)
    return avertissements, sessions_creees, nb_discipolat


# ---------------------------------------------------------------------
#  Liste, formulaire, suppression
# ---------------------------------------------------------------------
@login_required(login_url='connexion')
def baptise_list(request):
    search = request.GET.get('search', '').strip()
    statut = request.GET.get('statut', '').strip()
    sessions = donnees_de_eglise(SessionBapteme.objects.all(), request)
    if search:
        sessions = sessions.filter(
            Q(libelle__icontains=search) | Q(responsable_cours__icontains=search)
            | Q(pasteur_departement__icontains=search) | Q(officiant__icontains=search)
            | Q(inscrits__nom_complet__icontains=search)
        ).distinct()
    if statut:
        sessions = sessions.filter(statut=statut)
    sessions = (
        sessions.prefetch_related(Prefetch('inscrits', queryset=Baptise.objects.select_related(
            'cours_bapteme__session_cours').order_by('nom_inv', 'prenoms_inv')))
        .order_by('-date_debut', '-pk')
    )
    return render(request, 'session_bapteme_list.html', {
        'sessions': paginer(request, sessions), 'search': search, 'statut': statut,
        'statuts': SessionBapteme.STATUT_CHOICES, 'cfg': CFG, 'urls': URLS,
    })


def _formulaire(request, pk=None, readonly=False):
    session = objet_de_eglise(SessionBapteme, request, pk) if pk else None
    if session and not readonly and verrou_session(request, session, 'modifier'):
        return redirect('baptise_detail', pk=session.pk)
    eglise = eglise_de_saisie(request)
    lignes = _lignes_existantes(session)

    if request.method == 'POST' and not readonly:
        form = SessionBaptemeForm(request.POST, instance=session)
        ids = _ids_post(request)
        if form.is_valid():
            with transaction.atomic():
                obj = form.save(commit=False)
                if eglise is not None:
                    obj.eglise = eglise
                tracer_auteur(request, obj, creation=session is None)
                obj.save()
                avertissements, sessions_creees, nb_discipolat = _synchroniser(request, obj, ids)
            for texte in avertissements:
                messages.warning(request, texte)
            texte = f"Baptême enregistré avec succès ({obj.inscrits.count()} baptisé(s))."
            if nb_discipolat:
                texte += f" {nb_discipolat} baptisé(s) inscrit(s) automatiquement au cours de discipolat."
            if sessions_creees:
                texte += " Cours de discipolat créé : " + " ; ".join(f"« {l} »" for l in sessions_creees) + \
                         " (complétez son en-tête depuis la page Discipolat)."
            messages.success(request, texte)
            return redirect(URLS['list'])
        lignes = _lignes_depuis_post(request, session, ids)
    else:
        form = SessionBaptemeForm(instance=session)

    if readonly:
        titre = "Baptême : consultation"
    elif session:
        titre = f"Modifier le baptême : {session.libelle}"
    else:
        titre = "Nouveau baptême"
    return render(request, 'session_bapteme_form.html', {
        'form': form, 'session': session, 'lignes': lignes, 'readonly': readonly, 'title': titre,
        'cfg': CFG, 'urls': URLS, 'eglises_noms': _noms_eglises(request),
    })


@login_required(login_url='connexion')
def baptise_detail(request, pk):
    return _formulaire(request, pk, readonly=True)


@login_required(login_url='connexion')
def baptise_create(request):
    return _formulaire(request)


@login_required(login_url='connexion')
def baptise_update(request, pk):
    return _formulaire(request, pk)


@login_required(login_url='connexion')
def baptise_delete(request, pk):
    session = objet_de_eglise(SessionBapteme, request, pk)
    if verrou_session(request, session, 'supprimer'):
        return redirect(URLS['list'])
    if request.method == 'POST':
        try:
            with transaction.atomic():
                for baptise in session.inscrits.all():
                    _retirer_baptise(baptise)
                session.delete()
            messages.success(request, "Baptême supprimé avec ses baptisés.")
        except ProtectedError:
            messages.error(
                request,
                "Suppression impossible : certains baptisés ont déjà terminé leur discipolat ou sont déclarés membres.",
            )
        return redirect(URLS['list'])
    return render(request, 'session_bapteme_confirm_delete.html', {
        'session': session, 'cfg': CFG, 'urls': URLS, 'nb_inscrits': session.inscrits.count(),
    })


# ---------------------------------------------------------------------
#  Recherche AJAX : invités inscrits au cours de baptême
# ---------------------------------------------------------------------
@login_required(login_url='connexion')
def recherche_inscrits_cours_bapteme(request):
    q = request.GET.get('q', '').strip()
    nom_eglise = request.GET.get('eglise', '').strip()
    personnes = donnees_de_eglise(CoursBapteme.objects.all(), request).select_related('eglise', 'session_cours')
    # Seuls les inscrits au cours qui ne sont PAS ENCORE baptisés sont proposés.
    personnes = personnes.exclude(pk__in=Baptise.objects.values('pk'))
    if q:
        condition = Q()
        if q.isdigit():
            condition |= Q(pk=int(q))
        mots = Q()
        for mot in q.split():
            mots &= Q(nom_inv__icontains=mot) | Q(prenoms_inv__icontains=mot) | Q(nom_complet__icontains=mot)
        personnes = personnes.filter(condition | mots)
    if nom_eglise:
        personnes = personnes.filter(eglise__nom_eglise__icontains=nom_eglise)
    personnes = personnes.order_by('nom_inv', 'prenoms_inv')
    total = personnes.count()
    personnes = list(personnes[:LIMITE_RECHERCHE])
    deja = set(Baptise.objects.filter(pk__in=[p.pk for p in personnes]).values_list('pk', flat=True))
    return JsonResponse({
        'total': total, 'tronque': total > len(personnes),
        'resultats': [{
            'id': p.pk, 'nom_complet': _nom(p), 'date_nais': _date_fr(p.date_nais),
            'sexe': _sexe_libelle(p), 'telephone': _vide(p.telephone_inv),
            'cours': _libelle_cours(p), 'deja_inscrit': p.pk in deja,
        } for p in personnes],
    })


# ---------------------------------------------------------------------
#  État imprimable et export Excel
# ---------------------------------------------------------------------
def _donnees_etat(request, pk):
    session = objet_de_eglise(SessionBapteme, request, pk)
    inscrits = list(session.inscrits.select_related(
        'cours_bapteme__session_cours', 'ministere_affecte__ministere_departement',
    ).order_by('nom_inv', 'prenoms_inv'))
    infos = _infos_membres(b.pk for b in inscrits)

    def abrege(b):
        # Ministère de la fiche membre, sinon ministère d'affectation du baptisé
        depuis_membre = infos.get(b.pk, {}).get('ministere_abrege')
        if depuis_membre:
            return depuis_membre
        if b.ministere_affecte_id and b.ministere_affecte.ministere_departement_id:
            return _abrege_valide(b.ministere_affecte.ministere_departement.ministere_abrege)
        return ''

    lignes = [{
        'numero': i, 'id': b.pk, 'nom_complet': _nom(b), 'date_nais': _date_fr(b.date_nais),
        'telephone': b.telephone_inv or 'Aucun', 'cours': _libelle_cours(b) or 'Aucun',
        'certificat': b.numero_certificat or 'Aucun',
        'sexe': _sexe_libelle(b), 'ministere_abrege': abrege(b) or 'Aucun',
    } for i, b in enumerate(inscrits, start=1)]
    hommes, femmes = _effectifs_sexe(inscrits)
    return {
        'session': session, 'lignes': lignes, 'total': len(lignes),
        'effectif_hommes': hommes, 'effectif_femmes': femmes,
        'numero_etat': f"{CFG['code']}-{session.pk:05d}",
        'eglise_nom': session.eglise.nom_eglise if session.eglise_id else 'Toutes les églises',
        'edite_le': timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
        'edite_par': request.user.get_full_name() or request.user.get_username(),
    }


@login_required(login_url='connexion')
def baptise_imprimer(request, pk):
    donnees = _donnees_etat(request, pk)
    donnees.update({'cfg': CFG, 'urls': URLS})
    return render(request, 'session_bapteme_etat.html', donnees)


@login_required(login_url='connexion')
def baptise_excel(request, pk):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    d = _donnees_etat(request, pk)
    session = d['session']
    wb = Workbook()
    ws = wb.active
    ws.title = 'État du baptême'

    fin = Side(style='thin', color='999999')
    bordure = Border(left=fin, right=fin, top=fin, bottom=fin)
    bleu = PatternFill('solid', fgColor='013947')
    gris = PatternFill('solid', fgColor='E8EEF1')
    colonnes = ['N°', 'ID', 'Nom complet', 'Date de naissance', 'Téléphone', 'Sexe', 'Ministère abrégé',
                'Cours de baptême suivi', 'N° certificat']
    n = len(colonnes)

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=n)
    ws['A1'] = CFG['titre_etat']
    ws['A1'].font = Font(bold=True, size=15, color='FFFFFF')
    ws['A1'].fill = bleu
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 26
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=n)
    ws['A2'] = f"{d['eglise_nom']}   |   N° {d['numero_etat']}"
    ws['A2'].alignment = Alignment(horizontal='center')
    ws['A2'].font = Font(bold=True)

    entete = [
        ('Libellé', session.libelle), ('Statut', session.get_statut_display()),
        ('Date de début', _date_fr(session.date_debut)), ('Date de fin', _date_fr(session.date_fin)),
        ('Lieu du baptême', session.lieu_bapteme or 'Aucun'), ('Officiant', session.officiant or 'Aucun'),
        ('Pasteur du département', session.pasteur_departement), ('Responsable', session.responsable_cours),
    ]
    ligne = 4
    for i in range(0, len(entete), 2):
        for j, (libelle, valeur) in enumerate(entete[i:i + 2]):
            col = 1 + j * 4
            ws.cell(row=ligne, column=col, value=libelle).font = Font(bold=True)
            ws.cell(row=ligne, column=col).fill = gris
            ws.merge_cells(start_row=ligne, start_column=col + 1, end_row=ligne, end_column=col + 2)
            ws.cell(row=ligne, column=col + 1, value=valeur)
        ligne += 1

    ligne += 1
    for col, titre in enumerate(colonnes, start=1):
        c = ws.cell(row=ligne, column=col, value=titre)
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = bleu
        c.border = bordure
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    premiere = ligne + 1
    for l in d['lignes']:
        ligne += 1
        valeurs = [l['numero'], l['id'], l['nom_complet'], l['date_nais'], l['telephone'],
                   l['sexe'], l['ministere_abrege'], l['cours'], l['certificat']]
        for col, v in enumerate(valeurs, start=1):
            c = ws.cell(row=ligne, column=col, value=v)
            c.border = bordure
            if col in (1, 2, 4, 6):
                c.alignment = Alignment(horizontal='center')

    ligne += 1
    ws.cell(row=ligne, column=1, value='Effectif Homme :').font = Font(bold=True)
    ws.cell(row=ligne, column=3, value=d['effectif_hommes']).font = Font(bold=True)
    ligne += 1
    ws.cell(row=ligne, column=1, value='Effectif Femme :').font = Font(bold=True)
    ws.cell(row=ligne, column=3, value=d['effectif_femmes']).font = Font(bold=True)

    ligne += 2
    ws.cell(row=ligne, column=1, value='Total des baptisés').font = Font(bold=True)
    ws.cell(row=ligne, column=3, value=d['total']).font = Font(bold=True)
    ligne += 2
    ws.cell(row=ligne, column=1, value=f"Édité le {d['edite_le']} par {d['edite_par']}").font = Font(italic=True, color='666666')

    for col, largeur in enumerate([6, 9, 34, 17, 18, 14, 20, 40, 20], start=1):
        ws.column_dimensions[get_column_letter(col)].width = largeur
    ws.freeze_panes = ws.cell(row=premiere, column=1)

    reponse = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    reponse['Content-Disposition'] = f'attachment; filename="{d["numero_etat"]}_bapteme.xlsx"'
    wb.save(reponse)
    return reponse



@login_required(login_url='connexion')
def baptise_liste_etat(request):
    """État imprimable de la liste des baptêmes (et de leurs baptisés), filtré par statut."""
    donnees = donnees_liste_etat(
        request, SessionBapteme, titre="LISTE DES BAPTÊMES", code='BP',
        champs_recherche=['libelle', 'responsable_cours', 'pasteur_departement', 'officiant'],
        promotion='promotion', colonne_extra=('N° certificat', 'numero_certificat'))
    return render(request, 'session_liste_etat.html', {**donnees, 'retour': 'baptise_list'})
