"""États imprimables (A4 paysage) des listes : pasteurs, membres, disciplines.

Chaque état reprend EXACTEMENT les mêmes filtres que l'écran de liste
correspondant (via les fonctions `_..._filtres` de views.py) et s'affiche
dans un gabarit unique : `liste_etat.html`. Les vues ne font que préparer :
les colonnes, les lignes, les cartes de totaux et les filtres appliqués.

Aucune pagination : un état imprimé contient toute la liste filtrée.
"""
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

from .permissions import est_admin_global
from .models import (
    ChampsMission, Eglise, RegionChampsMission, StationChampsMission,
    TypeChampsMission, ZoneChampsMission,
)
from .views import (
    _champs_mission_filtres,
    donnees_de_eglise,
    _disciplines_filtrees,
    _membres_filtres,
    _pasteurs_filtres,
    acces_centrale_ou_superuser,
    pasteur_access_required,
)

SEXES_HOMMES = ('M', 'Masculin')
SEXES_FEMMES = ('F', 'Féminin')


def _imprime_par(request):
    profil = getattr(request.user, 'profil', None)
    return profil.nom_affichage() if profil else request.user.get_username()


def _texte(valeur, defaut=''):
    """Valeur affichable : vide / None / « Aucun » deviennent `defaut`."""
    if valeur is None:
        return defaut
    valeur = str(valeur).strip()
    return defaut if valeur in ('', 'Aucun', 'None') else valeur


def _date(valeur):
    return valeur.strftime('%d/%m/%Y') if valeur else ''


def _repartition_sexe(lignes_sexe):
    hommes = sum(1 for s in lignes_sexe if s in SEXES_HOMMES)
    femmes = sum(1 for s in lignes_sexe if s in SEXES_FEMMES)
    return hommes, femmes


def _rendre_etat(request, *, titre, prefixe_numero, url_retour, url_etat,
                 colonnes, lignes, cartes, filtres_txt, signatures,
                 champs_filtres=None, avec_periode=False, periode=None):
    """Gabarit commun. `colonnes` : [(libellé, largeur CSS ou '')].
    `lignes` : liste de lignes ; chaque ligne est une liste de (texte, classe)."""
    return render(request, 'Champs_missionliste_etat.html', {
        'titre': titre,
        'colonnes': colonnes,
        'lignes': lignes,
        'total': len(lignes),
        'cartes': cartes,
        'filtres_txt': filtres_txt,
        'signatures': signatures,
        'numero_etat': f"{prefixe_numero}-{timezone.localdate().strftime('%Y%m%d')}",
        'url_retour': url_retour,
        'url_etat': url_etat,
        'query_string': request.GET.urlencode(),
        'champs_filtres': champs_filtres or {},
        'avec_periode': avec_periode,
        'periode': periode or {},
        'nb_colonnes': len(colonnes) + 1,
        'imprime_par': _imprime_par(request),
    })


# ---------------------------------------------------------------- Pasteurs
@login_required(login_url='connexion')
@pasteur_access_required
def pasteur_liste_etat(request):
    pasteurs, search = _pasteurs_filtres(request)
    pasteurs = pasteurs.select_related('champ_mission').only(
        'mle_pst', 'titre', 'nom_pst', 'prenoms_pst', 'nom_complet', 'fonction',
        'sexe', 'situationmatri', 'cel1', 'statut', 'date_prise_fonction',
        'champ_mission__nomduchamp',
    ).order_by('nom_pst', 'prenoms_pst')

    lignes, sexes, en_service = [], [], 0
    for p in pasteurs:
        sexes.append(p.sexe)
        if (p.statut or '').strip().lower() == 'en service':
            en_service += 1
        lignes.append([
            (_texte(p.mle_pst), 'c nw'),
            (_texte(p.titre), ''),
            (f"{p.nom_pst} {p.prenoms_pst}".strip(), ''),
            (_texte(p.fonction), ''),
            (_texte(p.sexe), 'c'),
            (_texte(p.situationmatri), ''),
            (_texte(p.cel1), 'nw'),
            (_texte(p.champ_mission.nomduchamp if p.champ_mission else ''), ''),
            (_date(p.date_prise_fonction), 'nw'),
            (p.anciennete_texte if p.date_prise_fonction else '', 'nw'),
            (_texte(p.statut), ''),
        ])
    hommes, femmes = _repartition_sexe(sexes)
    return _rendre_etat(
        request,
        titre="LISTE DES PASTEURS",
        prefixe_numero="LST-PST",
        url_retour=reverse('pasteur_list'),
        url_etat=reverse('pasteur_liste_etat'),
        colonnes=[
            ("Mle", '55px'), ("Titre", '80px'), ("Nom et prénoms", ''),
            ("Fonction", '110px'), ("Sexe", '55px'), ("Situation", '75px'),
            ("Téléphone", '85px'), ("Champ de mission", ''),
            ("Prise de fonction", '75px'), ("Ancienneté", '80px'), ("Statut", '70px'),
        ],
        lignes=lignes,
        cartes=[("Total pasteurs", len(lignes)), ("Hommes", hommes),
                ("Femmes", femmes), ("En service", en_service)],
        filtres_txt=[f"Recherche : {search}"] if search else ["Tous les pasteurs"],
        signatures=["Le Secrétaire", "Le Président"],
        champs_filtres={'search': search},
    )


# ----------------------------------------------------------------- Membres
@login_required(login_url='connexion')
def membre_liste_etat(request):
    membres, f = _membres_filtres(request)
    avec_eglise = est_admin_global(request.user)
    membres = membres.select_related('eglise').only(
        'nom', 'prenoms', 'nom_complet', 'sexe', 'age', 'Tel1', 'commune', 'quartier',
        'ministere_abrege', 'responsabilite', 'baptise', 'eglise__nom_eglise',
    ).order_by('nom', 'prenoms')

    lignes, sexes, baptises = [], [], 0
    for m in membres:
        sexes.append(m.sexe)
        if m.baptise:
            baptises += 1
        commune = _texte(m.commune)
        quartier = _texte(m.quartier)
        lignes.append([
            (_texte(m.nom_complet) or f"{m.nom or ''} {m.prenoms or ''}".strip(), ''),
            (_texte(m.sexe), 'c'),
            (m.age if m.age else '', 'c'),
            (_texte(m.Tel1), 'nw'),
            (f"{commune} / {quartier}" if commune and quartier else commune or quartier, ''),
            (_texte(m.ministere_abrege), ''),
            (_texte(m.responsabilite), ''),
            ("Oui" if m.baptise else "Non", 'c'),
          
        ])
        if avec_eglise:
            lignes[-1].insert(1, (m.eglise.nom_eglise if m.eglise else '', ''))
    hommes, femmes = _repartition_sexe(sexes)
    filtres_txt = []
    if f['search']:
        filtres_txt.append(f"Recherche : {f['search']}")
    if f['statut']:
        filtres_txt.append(f"Statut : {f['statut']}")
    if f['commune']:
        filtres_txt.append(f"Commune : {f['commune']}")
    if f['travailleur'] in ('0', '1'):
        filtres_txt.append("Travailleur : " + ("Oui" if f['travailleur'] == '1' else "Non"))
    if f['eglise'].isdigit():
        eg = Eglise.objects.filter(pk=int(f['eglise'])).values_list('nom_eglise', flat=True).first()
        if eg:
            filtres_txt.append(f"Église : {eg}")
    return _rendre_etat(
        request,
        titre="LISTE DES MEMBRES",
        prefixe_numero="LST-MBR",
        url_retour=reverse('membre_list'),
        url_etat=reverse('membre_liste_etat'),
        colonnes=[
            ("Nom et prénoms", ''), *([("Église", '')] if avec_eglise else []),
            ("Sexe", '55px'), ("Âge", '38px'),
            ("Téléphone", '90px'), ("Commune / Quartier", ''),
            ("Ministère", '90px'), ("Responsabilité", '100px'),
            ("Baptisé", '50px'), 
        ],
        lignes=lignes,
        cartes=[("Total membres", len(lignes)), ("Hommes", hommes),
                ("Femmes", femmes), ("Baptisés", baptises)],
        filtres_txt=filtres_txt or ["Tous les membres"],
        signatures=["Le Secrétaire", "Le Pasteur"],
        champs_filtres={k: v for k, v in f.items() if v},
    )


# -------------------------------------------------------------- Disciplines
@login_required(login_url='connexion')
def discipline_liste_etat(request):
    disciplines, f = _disciplines_filtrees(request)
    disciplines = disciplines.only(
        'date_disc', 'nom_prenoms', 'sexe', 'age_dec', 'dept', 'nature', 'type',
        'motif', 'observation',
    )

    lignes, sexes = [], []
    for d in disciplines:
        sexes.append(d.sexe)
        nature = _texte(d.nature)
        type_ = _texte(d.type)
        lignes.append([
            (_date(d.date_disc), 'nw'),
            (_texte(d.nom_prenoms), ''),
            (_texte(d.sexe), 'c'),
            (d.age_dec if d.age_dec else '', 'c'),
            (_texte(d.dept), ''),
            (nature if nature == type_ or not type_ else f"{nature} / {type_}", ''),
            (_texte(d.motif), ''),
            (_texte(d.observation), ''),
        ])
    hommes, femmes = _repartition_sexe(sexes)
    filtres_txt = [f"Période : du {f['date_debut'] or '…'} au {f['date_fin'] or '…'}"
                   if (f['date_debut'] or f['date_fin']) else "Période : toutes dates"]
    if f['search']:
        filtres_txt.append(f"Recherche : {f['search']}")
    return _rendre_etat(
        request,
        titre="LISTE DES DISCIPLINES",
        prefixe_numero="LST-DIS",
        url_retour=reverse('discipline_list'),
        url_etat=reverse('discipline_liste_etat'),
        colonnes=[
            ("Date", '70px'), ("Nom et prénoms", ''), ("Sexe", '55px'),
            ("Âge", '38px'), ("Département", '100px'), ("Nature", '90px'),
            ("Motif", ''), ("Observation", ''),
        ],
        lignes=lignes,
        cartes=[("Total disciplines", len(lignes)), ("Hommes", hommes), ("Femmes", femmes)],
        filtres_txt=filtres_txt,
        signatures=["Le Secrétaire", "Le Pasteur"],
        champs_filtres={'search': f['search']} if f['search'] else {},
        avec_periode=True,
        periode={'date_debut': f['date_debut'], 'date_fin': f['date_fin']},
    )


# --------------------------------------------------- Champs de mission 
@login_required(login_url='connexion')
@acces_centrale_ou_superuser("Vous n'êtes pas autorisé à accéder aux données des champs de mission.")
def champs_mission_liste_etat(request):
    """État de la LISTE des champs de mission (mêmes filtres que l'écran)."""
    champs, search = _champs_mission_filtres(request)
    lignes = []
    for c in champs.order_by('typedechamp__lib_type_champ', 'nomduchamp'):
        pasteurs = list(c.pasteurs.all())
        lignes.append([
            (_texte(c.typedechamp), ''),
            (_texte(c.nomduchamp), ''),
            (_texte(c.ResponsableChamp), ''),
            (_texte(c.ContactResponsableChamps), 'nw'),
            ('\n'.join(_texte(p.nom_complet) for p in pasteurs), 'pl'),
            ('\n'.join(_texte(p.cel1) for p in pasteurs), 'pl nw'),
        ])
    return _rendre_etat(
        request,
        titre="LISTE DES CHAMPS DE MISSION",
        prefixe_numero="LST-CHM",
        url_retour=reverse('champs_mission_list'),
        url_etat=reverse('champs_mission_liste_etat'),
        colonnes=[
            ("Type de champ", '95px'), ("Nom du champ", ''),
            ("Responsable du champ", '100px'), ("Contact du responsable", '90px'),
            ("Pasteur(s) affecté(s)", ''), ("Numéro(s)", '85px'),
        ],
        lignes=lignes,
        cartes=[("Total champs de mission", len(lignes))],
        filtres_txt=[f"Recherche : {search}"] if search else ["Tous les champs de mission"],
        signatures=["Le Secrétaire", "Le Président"],
        champs_filtres={'search': search},
    )


@login_required(login_url='connexion')
@acces_centrale_ou_superuser("Vous n'êtes pas autorisé à accéder aux données des champs de mission.")
def champs_mission_imprimer(request, pk):
    
    from django.shortcuts import get_object_or_404
    champ = get_object_or_404(
        ChampsMission.objects.select_related('typedechamp').prefetch_related(
            'pasteurs',
            'stationchampsmission_set__regionchampsmission_set__zonechampsmission_set',
        ),
        pk=pk,
    )
    return render(request, 'champs_mission_etat.html', {
        'champ': champ,
        'pasteurs': list(champ.pasteurs.all()),
        'stations': list(champ.stationchampsmission_set.all()),
        'numero_etat': f"CHM-{champ.pk:05d}",
        'edite_le': timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
        'edite_par': _imprime_par(request),
    })


# ------------------------------------------- Églises par hiérarchie de mission
_CHEMIN_REGION = 'nom_station__nomchampsmission'


def _entier(valeur):
    try:
        return int(valeur)
    except (TypeError, ValueError):
        return None


def _filtrer_eglises_hierarchie(eglises, f):
    """Applique les filtres Type / Champ / Station / Région / Zone.

    Une église est traçable par sa région directe OU, à défaut, par la
    région de sa zone : on teste donc les deux chemins (Q ... | Q ...).
    """
    def via_region(lookup, valeur):
        return (Q(**{f'NomRegion__{lookup}': valeur})
                | Q(**{f'NomZone__nom_region__{lookup}': valeur}))

    if f['type']:
        eglises = eglises.filter(via_region(f'{_CHEMIN_REGION}__typedechamp_id', f['type']))
    if f['champ']:
        eglises = eglises.filter(via_region(f'{_CHEMIN_REGION}_id', f['champ']))
    if f['station']:
        eglises = eglises.filter(via_region('nom_station_id', f['station']))
    if f['region']:
        eglises = eglises.filter(via_region('pk', f['region']))
    if f['zone']:
        eglises = eglises.filter(NomZone_id=f['zone'])
    return eglises


def _construire_arbre(eglises):
    """Transforme les églises en lignes à plat :
    Type > Champ > Station > Région > [Zone] > Églises.

    La zone est facultative : les églises rattachées directement à la
    région sont listées sous la région, avant ses zones. Les églises sans
    région sont regroupées à la fin pour ne jamais disparaître de l'état.
    """
    types, sans_region = {}, []
    for e in eglises:
        region = e.region_liee
        if region is None:
            sans_region.append(e)
            continue
        station = region.nom_station
        champ = station.nomchampsmission
        typ = champ.typedechamp
        t = types.setdefault(typ.pk, {'obj': typ, 'champs': {}})
        c = t['champs'].setdefault(champ.pk, {'obj': champ, 'stations': {}})
        st = c['stations'].setdefault(station.pk, {'obj': station, 'regions': {}})
        r = st['regions'].setdefault(region.pk, {'obj': region, 'directes': [], 'zones': {}})
        if e.NomZone_id:
            z = r['zones'].setdefault(e.NomZone_id, {'obj': e.NomZone, 'eglises': []})
            z['eglises'].append(e)
        else:
            r['directes'].append(e)

    def nb_region(r):
        return len(r['directes']) + sum(len(z['eglises']) for z in r['zones'].values())

    def nb_station(st):
        return sum(nb_region(r) for r in st['regions'].values())

    def nb_champ(c):
        return sum(nb_station(st) for st in c['stations'].values())

    def nb_type(t):
        return sum(nb_champ(c) for c in t['champs'].values())

    lignes, compteur = [], [0]

    def groupe(niveau, libelle, nb, profondeur):
        lignes.append({'kind': 'groupe', 'niveau': niveau, 'libelle': libelle,
                       'nb': nb, 'pad': 8 + profondeur * 16})

    def eglises_lignes(liste, profondeur):
        for e in sorted(liste, key=lambda x: (x.nom_eglise or '').lower()):
            compteur[0] += 1
            lignes.append({'kind': 'eglise', 'num': compteur[0], 'eglise': e,
                           'pad': 8 + profondeur * 16})

    for t in sorted(types.values(), key=lambda x: x['obj'].lib_type_champ.lower()):
        groupe('Type de champ', t['obj'].lib_type_champ, nb_type(t), 0)
        for c in sorted(t['champs'].values(), key=lambda x: x['obj'].nomduchamp.lower()):
            groupe('Champ', c['obj'].nomduchamp, nb_champ(c), 1)
            for st in sorted(c['stations'].values(), key=lambda x: x['obj'].nom_station.lower()):
                groupe('Station', st['obj'].nom_station, nb_station(st), 2)
                for r in sorted(st['regions'].values(), key=lambda x: x['obj'].nom_region.lower()):
                    groupe('Région', r['obj'].nom_region, nb_region(r), 3)
                    eglises_lignes(r['directes'], 4)
                    for z in sorted(r['zones'].values(), key=lambda x: x['obj'].nom_zone.lower()):
                        groupe('Zone', z['obj'].nom_zone, len(z['eglises']), 4)
                        eglises_lignes(z['eglises'], 5)
    if sans_region:
        groupe('Sans rattachement', "Églises non rattachées à une région", len(sans_region), 0)
        eglises_lignes(sans_region, 1)

    stats = {
        'types': len(types),
        'champs': sum(len(t['champs']) for t in types.values()),
        'stations': sum(len(c['stations']) for t in types.values() for c in t['champs'].values()),
        'regions': sum(len(st['regions']) for t in types.values()
                       for c in t['champs'].values() for st in c['stations'].values()),
        'zones': sum(len(r['zones']) for t in types.values() for c in t['champs'].values()
                     for st in c['stations'].values() for r in st['regions'].values()),
    }
    return lignes, stats


@login_required(login_url='connexion')
def eglise_hierarchie_etat(request):
    """État des églises regroupées par Type de champ > Champ > Station >
    Région > Zone (la zone n'apparaît que si elle existe)."""
    f = {k: _entier(request.GET.get(k)) for k in ('type', 'champ', 'station', 'region', 'zone')}

    eglises = donnees_de_eglise(
        Eglise.objects.select_related(
            'pasteur_actuel', 'NomZone',
            'NomRegion__nom_station__nomchampsmission__typedechamp',
            'NomZone__nom_region__nom_station__nomchampsmission__typedechamp',
        ),
        request,
        champ='pk',
    )
    eglises = _filtrer_eglises_hierarchie(eglises, f)
    lignes, stats = _construire_arbre(list(eglises))
    total = sum(1 for l in lignes if l['kind'] == 'eglise')

    filtres_txt = []
    for cle, modele, champ_nom, libelle in (
        ('type', TypeChampsMission, 'lib_type_champ', 'Type'),
        ('champ', ChampsMission, 'nomduchamp', 'Champ'),
        ('station', StationChampsMission, 'nom_station', 'Station'),
        ('region', RegionChampsMission, 'nom_region', 'Région'),
        ('zone', ZoneChampsMission, 'nom_zone', 'Zone'),
    ):
        if f[cle]:
            obj = modele.objects.filter(pk=f[cle]).first()
            if obj:
                filtres_txt.append(f"{libelle} : {getattr(obj, champ_nom)}")

    return render(request, 'eglise_hierarchie_etat.html', {
        'titre': "ÉGLISES PAR CHAMP DE MISSION",
        'lignes': lignes,
        'total': total,
        'stats': stats,
        'filtres_txt': filtres_txt or ["Toutes les églises"],
        'f': f,
        'choix_types': TypeChampsMission.objects.order_by('lib_type_champ'),
        'choix_champs': ChampsMission.objects.order_by('nomduchamp'),
        'choix_stations': StationChampsMission.objects.order_by('nom_station'),
        'choix_regions': RegionChampsMission.objects.order_by('nom_region'),
        'choix_zones': ZoneChampsMission.objects.select_related('nom_region').order_by('nom_zone'),
        'url_retour': reverse('eglise_list'),
        'url_etat': reverse('eglise_hierarchie_etat'),
        'numero_etat': f"EGL-HIE-{timezone.localdate().strftime('%Y%m%d')}",
        'imprime_par': _imprime_par(request),
        'signatures': ["Le Secrétaire", "Le Président"],
    })
