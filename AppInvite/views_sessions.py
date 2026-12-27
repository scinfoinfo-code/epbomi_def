# -*- coding: utf-8 -*-
"""
Cours de baptême et cours de discipolat : structure PÈRE / FILS.

  PÈRE : le cours (libellé, dates, pasteur du département, responsable, statut)
         -> SessionCoursBapteme / SessionDiscipolat
  FILS : chaque invité (ou baptisé) inscrit à ce cours
         -> CoursBapteme / Discipolat (lignes de détail, comme une facture)

Les deux modules partagent le même code : seule la configuration (CONFIGS)
change. Les noms d'URL historiques (cours_bapteme_*, discipolat_*) sont
conservés pour que les menus et les autorisations existants continuent de
fonctionner.
"""
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Prefetch, Q
from django.db.models.deletion import ProtectedError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from AppInvite.utils import tracer_auteur

from .form import SessionCoursBaptemeForm, SessionDiscipolatForm
from .models import (
    Baptise, CoursBapteme, Discipolat, Eglise, Invite, Membre, MembreMinistere, MinistereAuSeinEglise,
    MinistereDepartement, SessionCoursBapteme, SessionDiscipolat,
    affecter_membre_ministere, creer_membre_depuis_invite,
)
from .views import (
    _copier_champs_invite, donnees_de_eglise, eglise_connectee, eglise_de_saisie,
    objet_de_eglise, paginer, verrou_session,
)

CONFIGS = {
    'cours_bapteme': {
        'Session': SessionCoursBapteme, 'Ligne': CoursBapteme, 'Source': Invite,
        'Form': SessionCoursBaptemeForm, 'fk': 'session_cours', 'prefix': 'cours_bapteme',
        'titre': 'Cours de baptême', 'icone': 'fas fa-water',
        'libelle_source': 'invités', 'libelle_ligne': "Invités inscrits à ce cours",
        'colonne_nom': 'Invité', 'code': 'CB', 'titre_etat': 'ÉTAT DU COURS DE BAPTÊME',
        # Pages propres au cours de baptême : session_cours_bapteme_{list,form,confirm_delete,etat}.html
        'tpl': 'session_cours_bapteme',
        # Pas de colonnes Membre / Ministère / Affectation pour le cours de baptême
        'affectation': False,
    },
    'discipolat': {
        'Session': SessionDiscipolat, 'Ligne': Discipolat, 'Source': Baptise,
        'Form': SessionDiscipolatForm, 'fk': 'session_discipolat', 'prefix': 'discipolat',
        'titre': 'Cours de discipolat', 'icone': 'fas fa-book-open',
        'libelle_source': 'baptisés', 'libelle_ligne': "Baptisés inscrits à ce cours",
        'colonne_nom': 'Baptisé', 'code': 'DS', 'titre_etat': 'ÉTAT DU COURS DE DISCIPOLAT',
        # Pages propres au discipolat : session_discipolat_{list,form,confirm_delete,etat}.html
        'tpl': 'session_discipolat',
        'affectation': True,
    },
}


def _sources_inscriptibles(queryset, cfg):
    """Ne garde, pour l'inscription au COURS DE BAPTÊME, que les invités PAS ENCORE
    baptisés : on exclut ceux dont la fiche indique « Déjà baptisé » et ceux déjà
    enregistrés dans la table des baptisés. Les autres étapes (discipolat) ne sont
    pas concernées : leur source est justement la table des baptisés."""
    if cfg['Source'] is Invite:
        queryset = queryset.exclude(deja_baptise=True).exclude(
            pk__in=Baptise.objects.values('pk'))
    return queryset


def _urls(cfg):
    p = cfg['prefix']
    noms = ['list', 'create', 'detail', 'update', 'delete', 'imprimer', 'excel']
    if cfg.get('affectation'):
        noms.append('affecter')
    return {k: f"{p}_{k}" for k in noms}


def _nom(o):
    return (o.nom_complet or f"{o.nom_inv or ''} {o.prenoms_inv or ''}").strip()


def _date_fr(d):
    return d.strftime('%d/%m/%Y') if d else ''


def _ligne_ctx(invite, date_inscription, statut):
    return {
        'id': invite.pk,
        'nom_complet': _nom(invite),
        'date_nais': _date_fr(invite.date_nais),
        'sexe': _sexe_libelle(invite),
        'date_inscription': date_inscription.isoformat() if date_inscription else date.today().isoformat(),
        'statut': statut,
    }


def _sexe_libelle(invite):
    """Sexe lisible d'un invité (M / F -> Masculin / Féminin)."""
    return {'M': 'Masculin', 'F': 'Féminin'}.get(getattr(invite, 'sexe', None), 'Aucun')


def _effectifs_sexe(personnes):
    """(nombre d'hommes, nombre de femmes) parmi les inscrits d'un état."""
    personnes = list(personnes)
    return (sum(1 for p in personnes if getattr(p, 'sexe', None) == 'M'),
            sum(1 for p in personnes if getattr(p, 'sexe', None) == 'F'))


def _abrege_valide(valeur):
    valeur = (valeur or '').strip()
    return '' if valeur.lower() in ('', 'aucun', 'none') else valeur


def _infos_membres(pks):
    """Pour chaque inscrit : est-il devenu membre et dans quel ministère ?"""
    pks = list(pks)
    if not pks:
        return {}
    membres = {m.invite_source_id: m for m in Membre.objects.filter(invite_source_id__in=pks)}
    actuelles = {
        a.membre_id: a for a in MembreMinistere.objects.filter(
            membre_id__in=[m.pk for m in membres.values()], date_fin__isnull=True)
    }
    infos = {}
    for pk, membre in membres.items():
        affectation = actuelles.get(membre.pk)
        abrege = _abrege_valide(affectation.ministere_abrege) if affectation is not None else ''
        abrege = abrege or _abrege_valide(membre.ministere_abrege)
        if affectation is not None:
            ministere = affectation.ministere_libelle
        elif membre.ministere_abrege and membre.ministere_abrege.strip().lower() not in ('', 'aucun', 'none'):
            ministere = membre.ministere_abrege
        else:
            ministere = ''
        infos[pk] = {'est_membre': True, 'ministere': ministere, 'ministere_abrege': abrege}
    return infos


def _enrichir_membres(lignes):
    infos = _infos_membres(l['id'] for l in lignes)
    for l in lignes:
        info = infos.get(l['id'], {})
        l['est_membre'] = bool(info.get('est_membre'))
        l['ministere'] = info.get('ministere', '')
    return lignes


def _ids_post(request):
    vus, ids = set(), []
    for valeur in request.POST.getlist('lignes'):
        if valeur.isdigit() and int(valeur) not in vus:
            vus.add(int(valeur))
            ids.append(int(valeur))
    return ids


def _date_iso(texte):
    try:
        return date.fromisoformat((texte or '').strip())
    except ValueError:
        return None


# ---------------------------------------------------------------------
#  Liste des cours (pères) avec détail déroulant des inscrits (fils)
# ---------------------------------------------------------------------
def _liste(request, cfg):
    Session, Ligne = cfg['Session'], cfg['Ligne']
    search = request.GET.get('search', '').strip()
    statut = request.GET.get('statut', '').strip()

    sessions = donnees_de_eglise(Session.objects.all(), request)
    if search:
        sessions = sessions.filter(
            Q(libelle__icontains=search) | Q(responsable_cours__icontains=search)
            | Q(pasteur_departement__icontains=search)
            | Q(inscrits__nom_complet__icontains=search)
        ).distinct()
    if statut:
        sessions = sessions.filter(statut=statut)
    sessions = (
        sessions.prefetch_related(Prefetch('inscrits', queryset=Ligne.objects.order_by('nom_inv', 'prenoms_inv')))
        .order_by('-date_debut', '-pk')
    )
    return render(request, f"{cfg['tpl']}_list.html", {
        'sessions': paginer(request, sessions), 'search': search, 'statut': statut,
        'statuts': Session.STATUT_CHOICES, 'cfg': cfg, 'urls': _urls(cfg),
    })


# ---------------------------------------------------------------------
#  Création / modification / consultation d'un cours et de ses lignes
# ---------------------------------------------------------------------
def _lignes_existantes(session, cfg):
    if session is None:
        return []
    lignes = session.inscrits.order_by('nom_inv', 'prenoms_inv')
    return _enrichir_membres([_ligne_ctx(l, l.date_inscription, l.statut) for l in lignes])


def _lignes_depuis_post(request, cfg, session, ids):
    """Reconstitue les lignes saisies quand le formulaire est ré-affiché
    après une erreur de validation."""
    existantes = {l.pk: l for l in session.inscrits.all()} if session else {}
    sources = {s.pk: s for s in donnees_de_eglise(cfg['Source'].objects.filter(pk__in=ids), request)}
    lignes = []
    for pk in ids:
        personne = existantes.get(pk) or sources.get(pk)
        if personne is None:
            continue
        statut = request.POST.get(f'statut_{pk}') or 'EN_COURS'
        lignes.append(_ligne_ctx(personne, _date_iso(request.POST.get(f'date_insc_{pk}')), statut))
    return _enrichir_membres(lignes)


def _statut_ligne(request, pk, codes_statut, session, bascule_termine):
    """Statut d'une ligne : celui choisi pour l'inscrit. Quand le cours passe à
    « Terminé », les inscrits encore « En cours » deviennent « Terminé » par
    défaut ; un autre statut choisi (ex. « Abandonné ») est conservé."""
    statut = request.POST.get(f'statut_{pk}')
    if statut not in codes_statut:
        statut = 'TERMINE' if session.statut == 'TERMINE' else 'EN_COURS'
    if bascule_termine and statut == 'EN_COURS':
        statut = 'TERMINE'
    return statut


def _promouvoir_termines_en_membres(session, auteur):
    """Discipolat : tous les inscrits au statut « Terminé » deviennent membres.
    Retourne le nombre de NOUVEAUX membres créés."""
    aujourd_hui = timezone.now().date()
    crees = 0
    lignes = list(session.inscrits.filter(statut='TERMINE').select_related('eglise'))
    if not lignes:
        return 0
    # Performance : les fiches Membre déjà créées sont chargées en UNE requête
    # (avant : une requête de recherche par inscrit dans creer_membre_depuis_invite).
    existants = {m.invite_source_id: m for m in Membre.objects.filter(
        invite_source_id__in=[ligne.pk for ligne in lignes])}
    with transaction.atomic():
        for ligne in lignes:
            membre = existants.get(ligne.pk)
            if membre is not None:
                cree = False
            else:
                membre, cree = creer_membre_depuis_invite(
                    ligne, auteur=f"Système (discipolat terminé) - {auteur}")
            crees += int(cree)
            if membre.eglise_id is None and (ligne.eglise_id or session.eglise_id):
                eglise_id = ligne.eglise_id or session.eglise_id
                Membre.objects.filter(pk=membre.pk).update(eglise_id=eglise_id)
            if not ligne.declare_membre:
                type(ligne).objects.filter(pk=ligne.pk).update(
                    declare_membre=True, date_declaration_membre=aujourd_hui)
    return crees


def _synchroniser(request, cfg, session, ids, bascule_termine=False):
    """Aligne les inscrits en base sur les lignes envoyées par le formulaire :
    suppression des lignes retirées, mise à jour des lignes conservées,
    création des nouvelles lignes. Les inscrits « Terminé » deviennent membres.
    Retourne la liste des avertissements."""
    Ligne, Source, fk = cfg['Ligne'], cfg['Source'], cfg['fk']
    codes_statut = {code for code, _ in Ligne.STATUT_CHOICES}
    avertissements = []
    actuelles = {l.pk: l for l in session.inscrits.all()}

    for pk, ligne in actuelles.items():
        if pk in ids:
            continue
        if ligne.statut == 'TERMINE':
            avertissements.append(f"« {_nom(ligne)} » est terminé : il ne peut plus être retiré.")
            continue
        try:
            with transaction.atomic():
                # keep_parents : on retire seulement la ligne, jamais la fiche Invité
                ligne.delete(keep_parents=True)
        except ProtectedError:
            avertissements.append(
                f"« {_nom(ligne)} » n'a pas pu être retiré : cette personne est déjà enregistrée à l'étape suivante du parcours."
            )

    for pk in ids:
        if pk in actuelles:
            if actuelles[pk].statut == 'TERMINE':
                continue   # inscrit terminé : statut et date figés
            maj = {'statut': _statut_ligne(request, pk, codes_statut, session, bascule_termine)}
            date_insc = _date_iso(request.POST.get(f'date_insc_{pk}'))
            if date_insc:
                maj['date_inscription'] = date_insc
            if maj:
                Ligne.objects.filter(pk=pk).update(**maj)

    nouveaux = [pk for pk in ids if pk not in actuelles]
    if nouveaux:
        sources = {s.pk: s for s in donnees_de_eglise(Source.objects.filter(pk__in=nouveaux), request)}
        deja = set(Ligne.objects.filter(pk__in=nouveaux).values_list('pk', flat=True))
        # Cours de baptême : les invités déjà baptisés sont refusés même si l'identifiant
        # a été envoyé directement (sécurité côté serveur, en plus du filtre du pop-up).
        autorises = {s.pk for s in _sources_inscriptibles(Source.objects.filter(pk__in=nouveaux), cfg)}
        for pk in nouveaux:
            source = sources.get(pk)
            if source is None:
                avertissements.append(f"Personne introuvable (ID {pk}) : ligne ignorée.")
                continue
            if pk not in autorises:
                avertissements.append(f"« {_nom(source)} » est déjà baptisé : il ne peut pas être inscrit au cours de baptême.")
                continue
            if pk in deja:
                avertissements.append(f"« {_nom(source)} » est déjà inscrit à un cours : ligne ignorée (pas de doublon).")
                continue
            ligne = Ligne()
            _copier_champs_invite(ligne, source)
            setattr(ligne, fk, session)
            if Source is Baptise:
                ligne.baptise = source
            ligne.statut = _statut_ligne(request, pk, codes_statut, session, bascule_termine)
            ligne.date_inscription = _date_iso(request.POST.get(f'date_insc_{pk}')) or date.today()
            tracer_auteur(request, ligne, creation=True)
            ligne.save()
            if session.eglise_id is None and source.eglise_id:
                # superutilisateur : le cours prend l'église de ses inscrits
                session.eglise_id = source.eglise_id
                session.save(update_fields=['eglise'])

    # Inscrits « Terminé » : ils deviennent automatiquement membres de l'église
    # (l'affectation à un ministère se fait ensuite avec le bouton « Affectation »).
    # Uniquement pour le discipolat : un cours de baptême terminé ne crée PAS de fiche Membre.
    if not cfg.get('affectation'):
        # Cours de baptême « Terminé » : les inscrits terminés sont considérés baptisés
        # et inscrits directement au discipolat (voir views_bapteme.promouvoir_cours_termine).
        if session.statut == 'TERMINE':
            from .views_bapteme import promouvoir_cours_termine
            nb_baptises, nb_discipolat = promouvoir_cours_termine(request, session)
            if nb_baptises or nb_discipolat:
                messages.info(
                    request,
                    f"Cours terminé : {nb_baptises} inscrit(s) enregistré(s) comme baptisé(s) et "
                    f"{nb_discipolat} inscrit(s) au discipolat (prêts pour l'affectation aux ministères).")
        return avertissements
    auteur = request.user.get_full_name() or request.user.get_username()
    termines = session.inscrits.filter(statut='TERMINE')
    deja_membres = set(Membre.objects.filter(
        invite_source_id__in=[l.pk for l in termines]).values_list('invite_source_id', flat=True))
    for ligne in termines:
        if ligne.pk not in deja_membres:
            creer_membre_depuis_invite(ligne, auteur=f"Système (cours terminé) - {auteur}")
    return avertissements


def _formulaire(request, cfg, pk=None, readonly=False):
    Session, Form = cfg['Session'], cfg['Form']
    session = objet_de_eglise(Session, request, pk) if pk else None
    if session and not readonly and verrou_session(request, session, 'modifier'):
        return redirect(_urls(cfg)['detail'], pk=session.pk)
    eglise = eglise_de_saisie(request)
    lignes = _lignes_existantes(session, cfg)
    statut_avant = session.statut if session else None

    if request.method == 'POST' and not readonly:
        form = Form(request.POST, instance=session)
        ids = _ids_post(request)
        if form.is_valid():
            with transaction.atomic():
                obj = form.save(commit=False)
                if eglise is not None:
                    obj.eglise = eglise
                tracer_auteur(request, obj, creation=session is None)
                obj.save()
                bascule = obj.statut == 'TERMINE' and statut_avant != 'TERMINE'
                avertissements = _synchroniser(request, cfg, obj, ids, bascule_termine=bascule)
            for texte in avertissements:
                messages.warning(request, texte)
            messages.success(request, f"{cfg['titre']} enregistré avec succès ({obj.inscrits.count()} inscrit(s)).")
            return redirect(_urls(cfg)['list'])
        lignes = _lignes_depuis_post(request, cfg, session, ids)
    else:
        form = Form(instance=session)

    if readonly:
        titre = f"{cfg['titre']} : consultation"
    elif session:
        titre = f"Modifier le cours : {session.libelle}"
    else:
        titre = f"Nouveau cours : {cfg['titre'].lower()}"
    return render(request, f"{cfg['tpl']}_form.html", {
        'form': form, 'session': session, 'lignes': lignes, 'readonly': readonly, 'title': titre,
        'cfg': cfg, 'urls': _urls(cfg), 'statuts_ligne': cfg['Ligne'].STATUT_CHOICES,
        'etape': cfg['prefix'],
        'eglises_noms': _noms_eglises(request),
        'ministeres': _ministeres_de(request, session) if cfg.get('affectation') else [],
    })


def _suppression(request, cfg, pk):
    session = objet_de_eglise(cfg['Session'], request, pk)
    if verrou_session(request, session, 'supprimer',
                      lignes_terminees=session.inscrits.filter(statut='TERMINE').count()):
        return redirect(_urls(cfg)['list'])
    if request.method == 'POST':
        try:
            with transaction.atomic():
                for ligne in session.inscrits.all():
                    ligne.delete(keep_parents=True)
                session.delete()
            messages.success(request, f"{cfg['titre']} supprimé avec ses inscriptions.")
        except ProtectedError:
            messages.error(
                request,
                "Suppression impossible : certains inscrits sont déjà enregistrés à l'étape suivante du parcours.",
            )
        return redirect(_urls(cfg)['list'])
    return render(request, f"{cfg['tpl']}_confirm_delete.html", {
        'session': session, 'cfg': cfg, 'urls': _urls(cfg), 'nb_inscrits': session.inscrits.count(),
    })


# ---------------------------------------------------------------------
#  Vues branchées dans urls.py (noms d'URL historiques conservés)
# ---------------------------------------------------------------------
@login_required(login_url='connexion')
def cours_bapteme_list(request):
    return _liste(request, CONFIGS['cours_bapteme'])


@login_required(login_url='connexion')
def cours_bapteme_detail(request, pk):
    return _formulaire(request, CONFIGS['cours_bapteme'], pk, readonly=True)


@login_required(login_url='connexion')
def cours_bapteme_create(request):
    return _formulaire(request, CONFIGS['cours_bapteme'])


@login_required(login_url='connexion')
def cours_bapteme_update(request, pk):
    return _formulaire(request, CONFIGS['cours_bapteme'], pk)


@login_required(login_url='connexion')
def cours_bapteme_delete(request, pk):
    return _suppression(request, CONFIGS['cours_bapteme'], pk)


@login_required(login_url='connexion')
def discipolat_list(request):
    return _liste(request, CONFIGS['discipolat'])


@login_required(login_url='connexion')
def discipolat_detail(request, pk):
    return _formulaire(request, CONFIGS['discipolat'], pk, readonly=True)


@login_required(login_url='connexion')
def discipolat_create(request):
    return _formulaire(request, CONFIGS['discipolat'])


@login_required(login_url='connexion')
def discipolat_update(request, pk):
    return _formulaire(request, CONFIGS['discipolat'], pk)


@login_required(login_url='connexion')
def discipolat_delete(request, pk):
    return _suppression(request, CONFIGS['discipolat'], pk)


# ---------------------------------------------------------------------
#  Recherche AJAX (ID, nom, prénom, église) pour ajouter des lignes
# ---------------------------------------------------------------------
LIMITE_RECHERCHE = 500


def _noms_eglises(request):
    """Noms des églises proposées dans la recherche par église."""
    eglises = donnees_de_eglise(Eglise.objects.all(), request, champ='pk')
    return list(eglises.order_by('nom_eglise').values_list('nom_eglise', flat=True))


@login_required(login_url='connexion')
def recherche_invites_liste(request):
    """Renvoie les personnes correspondant à la saisie : ID, nom complet, date
    de naissance (et église). Une recherche vide renvoie TOUTES les personnes
    (plafonnées à LIMITE_RECHERCHE) ; `eglise` filtre par nom d'église. Les
    personnes déjà inscrites à un cours sont signalées (`deja_inscrit`)."""
    cfg = CONFIGS.get(request.GET.get('etape', 'cours_bapteme'), CONFIGS['cours_bapteme'])
    q = request.GET.get('q', '').strip()
    nom_eglise = request.GET.get('eglise', '').strip()

    personnes = donnees_de_eglise(cfg['Source'].objects.all(), request).select_related('eglise')
    # Seules les personnes PAS ENCORE inscrites à cette étape sont proposées.
    personnes = personnes.exclude(pk__in=cfg['Ligne'].objects.values('pk'))
    # Cours de baptême : uniquement les invités pas encore baptisés.
    personnes = _sources_inscriptibles(personnes, cfg)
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
    ids = [p.pk for p in personnes]
    deja = set(cfg['Ligne'].objects.filter(pk__in=ids).values_list('pk', flat=True))
    return JsonResponse({
        'total': total,
        'tronque': total > len(personnes),
        'resultats': [{
            'id': p.pk, 'nom_complet': _nom(p), 'date_nais': _date_fr(p.date_nais),
            'eglise': p.eglise.nom_eglise if p.eglise_id else '',
            'deja_inscrit': p.pk in deja,
        } for p in personnes],
    })


# ---------------------------------------------------------------------
#  Affectation d'un inscrit « Terminé » (devenu membre) à un ministère
# ---------------------------------------------------------------------
def _ministeres_de(request, session):
    """MinistereAuSeinEglise proposés dans la fenêtre d'affectation."""
    ministeres = MinistereAuSeinEglise.objects.filter(
        ministere_departement__isnull=False,
    ).select_related('ministere_departement')
    if session is not None and session.eglise_id:
        ministeres = ministeres.filter(eglise_id=session.eglise_id)
    else:
        ministeres = donnees_de_eglise(ministeres, request)
    return list(ministeres.order_by('ministere_departement__designation_long'))


def _affectation(request, cfg, pk, invite_pk):
    if not cfg.get('affectation'):
        return JsonResponse({'ok': False, 'message': "L'affectation n'existe pas pour ce cours."}, status=404)
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'message': 'Méthode non autorisée.'}, status=405)
    session = objet_de_eglise(cfg['Session'], request, pk)
    ligne = get_object_or_404(session.inscrits.all(), pk=invite_pk)
    if ligne.statut != 'TERMINE':
        return JsonResponse({'ok': False, 'message': "Seuls les inscrits au statut « Terminé » peuvent être affectés."}, status=400)

    ministere_id = request.POST.get('ministere', '').strip()
    if not ministere_id.isdigit():
        return JsonResponse({'ok': False, 'message': 'Choisissez un ministère.'}, status=400)
    ministere = get_object_or_404(
        _ministeres_de_queryset(request, session), pk=int(ministere_id),
    )
    if not ministere.ministere_departement_id:
        return JsonResponse({
            'ok': False,
            'message': "Ce ministère au sein de l'église n'est associé à aucun ministère/département.",
        }, status=400)
    date_affectation = _date_iso(request.POST.get('date_affectation')) or timezone.now().date()

    auteur = request.user.get_full_name() or request.user.get_username()
    with transaction.atomic():
        membre, _ = creer_membre_depuis_invite(ligne, auteur=f"Système (cours terminé) - {auteur}")
        affecter_membre_ministere(
            membre, ministere.ministere_departement, date_affectation, auteur=auteur,
        )
        Baptise.objects.filter(pk=ligne.baptise_id).update(
            membre=membre, ministere_affecte=ministere,
            date_affectation_ministere=date_affectation,
        )
    return JsonResponse({
        'ok': True, 'est_membre': True,
        'ministere': (
            f"{ministere.ministere_departement.designation_long} "
            f"({ministere.ministere_departement.ministere_abrege})"
        ),
        'message': (
            f"{_nom(ligne)} est affecté(e) à "
            f"« {ministere.ministere_departement.designation_long} »."
        ),
    })


def _ministeres_de_queryset(request, session):
    ministeres = MinistereAuSeinEglise.objects.filter(
        ministere_departement__isnull=False,
    ).select_related('ministere_departement')
    if session.eglise_id:
        return ministeres.filter(eglise_id=session.eglise_id)
    return donnees_de_eglise(ministeres, request)


@login_required(login_url='connexion')
def discipolat_affecter(request, pk, invite_pk):
    return _affectation(request, CONFIGS['discipolat'], pk, invite_pk)

# ---------------------------------------------------------------------
#  État imprimable (modèle facture : en-tête + détail) et export Excel
# ---------------------------------------------------------------------
def _donnees_etat(request, cfg, pk):
    session = objet_de_eglise(cfg['Session'], request, pk)
    inscrits = list(session.inscrits.order_by('nom_inv', 'prenoms_inv'))
    infos = _infos_membres(l.pk for l in inscrits)
    lignes = []
    for i, l in enumerate(inscrits, start=1):
        info = infos.get(l.pk, {})
        lignes.append({
            'numero': i, 'id': l.pk, 'nom_complet': _nom(l), 'date_nais': _date_fr(l.date_nais),
            'telephone': l.telephone_inv or 'Aucun',
            'date_inscription': _date_fr(l.date_inscription), 'statut': l.get_statut_display(),
            'statut_code': l.statut,
            'membre': 'Oui' if info.get('est_membre') else 'Non',
            'ministere': info.get('ministere') or 'Aucun',
            'sexe': _sexe_libelle(l),
            'ministere_abrege': info.get('ministere_abrege') or 'Aucun',
        })
    hommes, femmes = _effectifs_sexe(inscrits)
    repartition = {}
    for l in lignes:
        repartition[l['statut']] = repartition.get(l['statut'], 0) + 1
    return {
        'session': session, 'lignes': lignes, 'total': len(lignes),
        'effectif_hommes': hommes, 'effectif_femmes': femmes,
        'repartition': sorted(repartition.items()),
        'numero_etat': f"{cfg['code']}-{session.pk:05d}",
        'eglise_nom': session.eglise.nom_eglise if session.eglise_id else 'Toutes les églises',
        'edite_le': timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
        'edite_par': request.user.get_full_name() or request.user.get_username(),
    }


def _imprimer(request, cfg, pk):
    donnees = _donnees_etat(request, cfg, pk)
    donnees.update({'cfg': cfg, 'urls': _urls(cfg)})
    return render(request, f"{cfg['tpl']}_etat.html", donnees)


def _excel(request, cfg, pk):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    d = _donnees_etat(request, cfg, pk)
    session = d['session']
    wb = Workbook()
    ws = wb.active
    ws.title = 'État du cours'[:31]

    fin = Side(style='thin', color='999999')
    bordure = Border(left=fin, right=fin, top=fin, bottom=fin)
    bleu = PatternFill('solid', fgColor='013947')
    gris = PatternFill('solid', fgColor='E8EEF1')
    colonnes = ['N°', 'ID', 'Nom complet', 'Date de naissance', 'Téléphone', 'Sexe']
    if cfg.get('affectation'):
        colonnes += ['Membre']
    colonnes += ['Ministère abrégé']
    n = len(colonnes)

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=n)
    ws['A1'] = cfg['titre_etat']
    ws['A1'].font = Font(bold=True, size=15, color='FFFFFF')
    ws['A1'].fill = bleu
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 26
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=n)
    ws['A2'] = f"{d['eglise_nom']}   |   N° {d['numero_etat']}"
    ws['A2'].alignment = Alignment(horizontal='center')
    ws['A2'].font = Font(bold=True)

    entete = [
        ('Libellé', session.libelle), ('Statut du cours', session.get_statut_display()),
        ('Date de début', _date_fr(session.date_debut)), ('Date de fin', _date_fr(session.date_fin)),
        ('Pasteur du département', session.pasteur_departement),
        ('Responsable du cours', session.responsable_cours),
    ]
    if cfg.get('affectation'):
        entete.append(('Promotion', session.promotion_affichee))
    ligne = 4
    for i in range(0, len(entete), 2):
        for j, (libelle, valeur) in enumerate(entete[i:i + 2]):
            col = 1 + j * 5
            ws.cell(row=ligne, column=col, value=libelle).font = Font(bold=True)
            ws.cell(row=ligne, column=col).fill = gris
            ws.merge_cells(start_row=ligne, start_column=col + 1, end_row=ligne, end_column=col + 3)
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
        valeurs = [l['numero'], l['id'], l['nom_complet'], l['date_nais'], l['telephone'], l['sexe']]
        if cfg.get('affectation'):
            valeurs += [l['membre']]
        valeurs += [l['ministere_abrege']]
        for col, v in enumerate(valeurs, start=1):
            c = ws.cell(row=ligne, column=col, value=v)
            c.border = bordure
            if col in (1, 2, 4, 6) or (cfg.get('affectation') and col == 7):
                c.alignment = Alignment(horizontal='center')

    ligne += 1
    ws.cell(row=ligne, column=1, value='Effectif Homme :').font = Font(bold=True)
    ws.cell(row=ligne, column=3, value=d['effectif_hommes']).font = Font(bold=True)
    ligne += 1
    ws.cell(row=ligne, column=1, value='Effectif Femme :').font = Font(bold=True)
    ws.cell(row=ligne, column=3, value=d['effectif_femmes']).font = Font(bold=True)

    ligne += 2
    ws.cell(row=ligne, column=1, value='Total des inscrits').font = Font(bold=True)
    ws.cell(row=ligne, column=3, value=d['total']).font = Font(bold=True)
    for statut, nombre in d['repartition']:
        ligne += 1
        ws.cell(row=ligne, column=1, value=statut)
        ws.cell(row=ligne, column=3, value=nombre)
    ligne += 2
    ws.cell(row=ligne, column=1, value=f"Édité le {d['edite_le']} par {d['edite_par']}").font = Font(italic=True, color='666666')

    largeurs = [6, 9, 34, 17, 18, 14] + ([10] if cfg.get('affectation') else []) + [20]
    for col, largeur in enumerate(largeurs, start=1):
        ws.column_dimensions[get_column_letter(col)].width = largeur
    ws.freeze_panes = ws.cell(row=premiere, column=1)

    reponse = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    reponse['Content-Disposition'] = f'attachment; filename="{d["numero_etat"]}_{cfg["prefix"]}.xlsx"'
    wb.save(reponse)
    return reponse


@login_required(login_url='connexion')
def cours_bapteme_imprimer(request, pk):
    return _imprimer(request, CONFIGS['cours_bapteme'], pk)


@login_required(login_url='connexion')
def cours_bapteme_excel(request, pk):
    return _excel(request, CONFIGS['cours_bapteme'], pk)


@login_required(login_url='connexion')
def discipolat_imprimer(request, pk):
    return _imprimer(request, CONFIGS['discipolat'], pk)


@login_required(login_url='connexion')
def discipolat_excel(request, pk):
    return _excel(request, CONFIGS['discipolat'], pk)
# ---------------------------------------------------------------------
#  État imprimé PAR MINISTÈRE (discipolat) : chaque ministère avec ses membres
#  une fois les affectations faites (bouton distinct de l'état du cours)
# ---------------------------------------------------------------------
def _donnees_etat_ministeres(request, pk):
    cfg = CONFIGS['discipolat']
    session = objet_de_eglise(cfg['Session'], request, pk)
    inscrits = list(session.inscrits.order_by('nom_inv', 'prenoms_inv'))
    infos = _infos_membres(l.pk for l in inscrits)
    membres = {m.invite_source_id: m for m in Membre.objects.filter(invite_source_id__in=[l.pk for l in inscrits])}
    actuelles = {
        a.membre_id: a for a in MembreMinistere.objects.filter(
            membre_id__in=[m.pk for m in membres.values()], date_fin__isnull=True)
    }

    groupes, sans_affectation = {}, []
    for l in inscrits:
        info = infos.get(l.pk, {})
        ministere = (info.get('ministere') or '').strip()
        if not ministere:
            sans_affectation.append({
                'id': l.pk, 'nom_complet': _nom(l), 'statut': l.get_statut_display(), 'statut_code': l.statut,
            })
            continue
        membre = membres.get(l.pk)
        affectation = actuelles.get(membre.pk) if membre else None
        groupe = groupes.setdefault(ministere, {
            'ministere': ministere, 'abrege': info.get('ministere_abrege') or '', 'membres': [],
            'hommes': 0, 'femmes': 0,
        })
        groupe['membres'].append({
            'id': l.pk, 'nom_complet': _nom(l), 'date_nais': _date_fr(l.date_nais),
            'sexe': _sexe_libelle(l), 'telephone': l.telephone_inv or 'Aucun',
            'date_affectation': _date_fr(affectation.date_debut) if affectation else '',
        })
        if l.sexe == 'M':
            groupe['hommes'] += 1
        elif l.sexe == 'F':
            groupe['femmes'] += 1

    liste = sorted(groupes.values(), key=lambda g: g['ministere'].lower())
    for g in liste:
        g['total'] = len(g['membres'])
        for i, m in enumerate(g['membres'], start=1):
            m['numero'] = i
    # Terminés non affectés : ceux qui bloquent le « une fois les affectations terminées ».
    en_attente = [x for x in sans_affectation if x['statut_code'] == 'TERMINE']
    return {
        'session': session, 'groupes': liste,
        'total_affectes': sum(g['total'] for g in liste),
        'nb_ministeres': len(liste),
        'sans_affectation': sans_affectation, 'en_attente': en_attente,
        'numero_etat': f"{cfg['code']}-{session.pk:05d}-MIN",
        'eglise_nom': session.eglise.nom_eglise if session.eglise_id else 'Toutes les églises',
        'edite_le': timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
        'edite_par': request.user.get_full_name() or request.user.get_username(),
    }


@login_required(login_url='connexion')
def discipolat_imprimer_ministeres(request, pk):
    donnees = _donnees_etat_ministeres(request, pk)
    donnees.update({'cfg': CONFIGS['discipolat'], 'urls': _urls(CONFIGS['discipolat'])})
    return render(request, 'session_discipolat_ministeres_etat.html', donnees)


# ---------------------------------------------------------------------
#  État imprimable d'une LISTE de cours, filtrée par statut
#  (cours de baptême, baptisés, discipolat) : mêmes filtres que la liste à l'écran.
# ---------------------------------------------------------------------
def donnees_liste_etat(request, Session, *, titre, code, champs_recherche, promotion=None,
                       colonne_extra=('Statut', 'statut_affiche')):
    """Contexte de l'état « liste » : les cours retenus par le filtre (recherche + statut) avec leurs inscrits.

    `promotion` : nom de l'attribut/propriété de la session qui donne la promotion (ou None).
    `colonne_extra` : (titre, attribut de l'inscrit) de la dernière colonne.
    """
    search = request.GET.get('search', '').strip()
    statut = request.GET.get('statut', '').strip()
    sessions = donnees_de_eglise(Session.objects.all(), request)
    if search:
        filtre = Q(inscrits__nom_complet__icontains=search)
        for champ in champs_recherche:
            filtre |= Q(**{f'{champ}__icontains': search})
        sessions = sessions.filter(filtre).distinct()
    if statut:
        sessions = sessions.filter(statut=statut)
    sessions = sessions.select_related('eglise').prefetch_related(
        Prefetch('inscrits', queryset=Session.inscrits.rel.related_model.objects.order_by('nom_inv', 'prenoms_inv'))
    ).order_by('-date_debut', '-pk')

    blocs, total_inscrits, hommes, femmes = [], 0, 0, 0
    for s in sessions:
        inscrits = list(s.inscrits.all())
        h, f = _effectifs_sexe(inscrits)
        hommes, femmes, total_inscrits = hommes + h, femmes + f, total_inscrits + len(inscrits)
        valeur_promotion = getattr(s, promotion, None) if promotion else None
        blocs.append({
            'session': s,
            'promotion': valeur_promotion if valeur_promotion not in (None, '') else 'Aucun',
            'avec_promotion': bool(promotion),
            'lignes': [{
                'numero': i, 'nom_complet': _nom(l), 'sexe': _sexe_libelle(l),
                'telephone': l.telephone_inv or 'Aucun',
                'extra': (getattr(l, colonne_extra[1], '') if colonne_extra[1] != 'statut_affiche'
                          else l.get_statut_display()) or 'Aucun',
            } for i, l in enumerate(inscrits, start=1)],
            'hommes': h, 'femmes': f,
        })
    libelle_statut = dict(Session.STATUT_CHOICES).get(statut, '') if statut else ''
    return {
        'titre_etat': titre, 'blocs': blocs, 'filtre_statut': libelle_statut or 'Tous les statuts',
        'filtre_recherche': search, 'nb_cours': len(blocs), 'total_inscrits': total_inscrits,
        'effectif_hommes': hommes, 'effectif_femmes': femmes, 'colonne_extra': colonne_extra[0],
        'numero_etat': f"{code}-LISTE",
        'eglise_nom_affiche': eglise_connectee(request).nom_eglise if eglise_connectee(request) else 'Toutes les églises',
        'edite_le': timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
        'edite_par': request.user.get_full_name() or request.user.get_username(),
    }


@login_required(login_url='connexion')
def cours_bapteme_liste_etat(request):
    donnees = donnees_liste_etat(
        request, SessionCoursBapteme, titre="LISTE DES COURS DE BAPTÊME", code='CB',
        champs_recherche=['libelle', 'responsable_cours', 'pasteur_departement'])
    return render(request, 'session_liste_etat.html', {**donnees, 'retour': 'cours_bapteme_list'})


@login_required(login_url='connexion')
def discipolat_liste_etat(request):
    donnees = donnees_liste_etat(
        request, SessionDiscipolat, titre="LISTE DES COURS DE DISCIPOLAT", code='DS',
        champs_recherche=['libelle', 'responsable_cours', 'pasteur_departement'],
        promotion='promotion_affichee')
    return render(request, 'session_liste_etat.html', {**donnees, 'retour': 'discipolat_list'})
