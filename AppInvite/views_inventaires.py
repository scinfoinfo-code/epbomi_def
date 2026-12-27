# -*- coding: utf-8 -*-
"""Module INVENTAIRES : Matériel, Stock de référence, Inventaire avant activité, Inventaire après activité.

Deux familles de pages :

1. MATÉRIEL (catalogue de l'église) : liste, création, modification, suppression.
   Sous-menu « Matériel », /inventaires/materiels/.

2. INVENTAIRES : UN SEUL modèle `Inventaire` avec un champ `type_inventaire`. Le type vient de
   l'adresse de la page (`type_slug`) :

       /inventaires/base/   -> BASE  : Stock de référence (sans événement)
       /inventaires/avant/  -> AVANT : inventaire avant activité (lié à un événement)
       /inventaires/apres/  -> APRES : inventaire après activité (même événement)

   Chaque type est un sous-menu distinct dans « Droits par profil » : on peut donc donner à un
   profil le droit de lire/créer le stock de référence sans lui donner les inventaires
   d'activité, etc.

PRÉ-REMPLISSAGE (voir `creer_lignes_initiales`)
   BASE  : le catalogue des matériels actifs ; quantités reprises du dernier stock de référence
           s'il existe, sinon 0.
   AVANT : AUCUNE ligne au départ : on choisit le matériel ligne par ligne (liste du matériel de
           l'église, bouton « Ajouter une ligne »). Pas de référence, pas d'écart : l'inventaire
           avant fixe seulement le point de départ de l'activité.
   APRES : les lignes de l'inventaire AVANT du même événement sont reprises (quantité constatée
           pré-remplie avec celle de « avant », à ajuster). ÉCART = quantité constatée APRÈS -
           quantité constatée AVANT (même matériel) : il donne les pertes, casses et consommations.

Droits : Admin église et Utilisateur ont tous les droits sur leur église ; les autres profils selon
les cases cochées dans « Droits par profil ». Les données sont toujours celles de l'église du compte.
"""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.db.models.deletion import ProtectedError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from AppInvite.utils import tracer_auteur

from .form import (
    InventaireForm, LigneInventaireActiviteFormSet, LigneInventaireFormSet, MaterielForm,
)
from .models import Inventaire, LigneInventaire, Materiel
from .views import a_le_droit, droit_requis, eglise_de_saisie, paginer

SOUS_MENU_MATERIEL = '/inventaires/materiels/'

# slug de l'adresse -> (type en base, adresse du sous-menu, titres et textes d'affichage)
TYPES = {
    'base': {
        'type': Inventaire.TYPE_BASE,
        'sous_menu': '/inventaires/base/',
        'titre': "Stock de référence",
        'titre_pluriel': "Stocks de référence",
        'icone': 'fa-boxes-stacked',
        'bouton': "Nouveau stock de référence",
        'aide': "Photo générale du stock de l'église, sans lien avec un événement.",
    },
    'avant': {
        'type': Inventaire.TYPE_AVANT,
        'sous_menu': '/inventaires/avant/',
        'titre': "Inventaire avant activité",
        'titre_pluriel': "Inventaires avant activité",
        'icone': 'fa-clipboard-check',
        'bouton': "Nouvel inventaire avant activité",
        'aide': "Lié à un événement ; le matériel se choisit ligne par ligne dans la liste du matériel.",
    },
    'apres': {
        'type': Inventaire.TYPE_APRES,
        'sous_menu': '/inventaires/apres/',
        'titre': "Inventaire après activité",
        'titre_pluriel': "Inventaires après activité",
        'icone': 'fa-clipboard-list',
        'bouton': "Nouvel inventaire après activité",
        'aide': "Lié au même événement ; pré-rempli à partir de l'inventaire avant. "
                "L'écart donne les pertes, casses et consommations.",
    },
}


# ---------------------------------------------------------------------------
# Outils communs
# ---------------------------------------------------------------------------

def _meta_ou_404(type_slug):
    meta = TYPES.get(type_slug)
    if meta is None:
        raise Http404("Type d'inventaire inconnu.")
    return meta


def _droit_inventaire(action):
    """Comme `droit_requis`, mais le sous-menu dépend du type d'inventaire de l'adresse
    (/inventaires/base/, /inventaires/avant/ ou /inventaires/apres/)."""
    def decorateur(view_func):
        @wraps(view_func)
        def wrapped_view(request, type_slug, *args, **kwargs):
            meta = _meta_ou_404(type_slug)
            if not a_le_droit(request, action, meta['sous_menu']):
                messages.error(request, "Votre profil n'est pas autorisé à effectuer cette action.")
                return redirect('accueil')
            return view_func(request, type_slug, *args, **kwargs)

        return login_required(login_url='connexion')(wrapped_view)

    return decorateur


def _inventaire_ou_404(request, type_slug, pk):
    """Inventaire de l'église du compte ET du type de l'adresse (un inventaire « avant » ne
    s'ouvre pas sous /inventaires/apres/)."""
    meta = _meta_ou_404(type_slug)
    eglise = eglise_de_saisie(request)
    return get_object_or_404(
        Inventaire.objects.select_related('eglise', 'evenement', 'inventaire_source'),
        pk=pk, type_inventaire=meta['type'], eglise=eglise if eglise is not None else None,
    )


def _materiel_ou_404(request, pk):
    eglise = eglise_de_saisie(request)
    return get_object_or_404(Materiel, pk=pk, eglise=eglise if eglise is not None else None)


# ---------------------------------------------------------------------------
# Pré-remplissage des lignes
# ---------------------------------------------------------------------------

def dernier_inventaire_base(eglise, exclure_pk=None):
    """Dernier stock de référence de l'église (date la plus récente) : c'est le « stock actuel »."""
    qs = Inventaire.objects.filter(eglise=eglise, type_inventaire=Inventaire.TYPE_BASE)
    if exclure_pk:
        qs = qs.exclude(pk=exclure_pk)
    return qs.order_by('-date_inventaire', '-id').first()


@transaction.atomic
def creer_lignes_initiales(inventaire):
    """Crée les lignes d'un inventaire neuf selon son type (voir l'en-tête du module).

    Retourne le nombre de lignes créées. Mémorise dans `inventaire_source` l'inventaire qui a
    servi de modèle (stock de référence pour AVANT, inventaire avant pour APRES)."""
    eglise = inventaire.eglise
    type_inv = inventaire.type_inventaire
    lignes = []
    source = None

    if type_inv == Inventaire.TYPE_APRES:
        source = Inventaire.objects.filter(
            eglise=eglise, type_inventaire=Inventaire.TYPE_AVANT, evenement=inventaire.evenement,
        ).first()
        if source is not None:
            for l in source.lignes.all():
                lignes.append(LigneInventaire(
                    inventaire=inventaire, materiel_id=l.materiel_id,
                    quantite_constatee=l.quantite_constatee,
                    etat=l.etat,
                ))
    elif type_inv == Inventaire.TYPE_AVANT:
        # Pas de lignes d'office : l'utilisateur choisit le matériel ligne par ligne.
        pass
    else:
        source = dernier_inventaire_base(eglise, exclure_pk=inventaire.pk)
        precedentes = {l.materiel_id: l for l in source.lignes.all()} if source else {}
        # Matériels actifs + ceux déjà comptés dans le stock de référence (même désactivés).
        materiels = Materiel.objects.filter(eglise=eglise).filter(
            Q(actif=True) | Q(pk__in=list(precedentes))
        ).order_by('designation')
        for m in materiels:
            precedente = precedentes.get(m.pk)
            quantite = precedente.quantite_constatee if precedente else 0
            lignes.append(LigneInventaire(
                inventaire=inventaire, materiel=m,
                quantite_constatee=quantite,
                etat=precedente.etat if precedente else LigneInventaire.ETAT_BON,
            ))

    LigneInventaire.objects.bulk_create(lignes)
    if source is not None:
        # update() : ne touche ni « modifié le » ni « modifié par ».
        Inventaire.objects.filter(pk=inventaire.pk).update(inventaire_source=source)
        inventaire.inventaire_source = source
    return len(lignes)


# ---------------------------------------------------------------------------
# MATÉRIEL
# ---------------------------------------------------------------------------

@login_required(login_url='connexion')
@droit_requis('lire', SOUS_MENU_MATERIEL)
def materiel_list(request):
    eglise = eglise_de_saisie(request)
    qs = Materiel.objects.filter(eglise=eglise) if eglise else Materiel.objects.none()
    search = request.GET.get('search', '').strip()
    categorie = ' '.join(request.GET.get('categorie', '').split())
    actif = request.GET.get('actif', '')
    if search:
        qs = qs.filter(
            Q(designation__icontains=search) | Q(code_materiel__icontains=search)
            | Q(categorie__icontains=search)
        )
    if categorie:
        qs = qs.filter(categorie__iexact=categorie)
    if actif == '1':
        qs = qs.filter(actif=True)
    elif actif == '0':
        qs = qs.filter(actif=False)
    categories = []
    if eglise:
        categories = [
            c for c in Materiel.objects.filter(eglise=eglise).order_by('categorie')
            .values_list('categorie', flat=True).distinct() if c
        ]
    qs = qs.annotate(nb_lignes=Count('lignes_inventaire')).order_by('designation')
    return render(request, 'materiel_list.html', {
        'materiels': paginer(request, qs),
        'search': search, 'categorie': categorie, 'categories': categories, 'actif': actif,
        'peut_creer': a_le_droit(request, 'creer', SOUS_MENU_MATERIEL),
        'peut_modifier': a_le_droit(request, 'modifier', SOUS_MENU_MATERIEL),
        'peut_supprimer': a_le_droit(request, 'supprimer', SOUS_MENU_MATERIEL),
        'title': "Matériel",
    })


def _formulaire_materiel(request, objet=None):
    eglise = objet.eglise if objet else eglise_de_saisie(request)
    if eglise is None:
        messages.error(request, "Connectez-vous avec un compte rattaché à une église pour saisir un matériel.")
        return redirect('materiel_list')
    if request.method == 'POST':
        form = MaterielForm(request.POST, instance=objet, eglise=eglise)
        if form.is_valid():
            materiel = form.save(commit=False)
            materiel.eglise = eglise  # l'église vient du profil, jamais du formulaire
            tracer_auteur(request, materiel, creation=objet is None)
            materiel.save()
            messages.success(request, f"Matériel « {materiel.designation} » enregistré avec succès.")
            return redirect('materiel_list')
    else:
        form = MaterielForm(instance=objet, eglise=eglise)
    return render(request, 'materiel_form.html', {
        'form': form, 'objet': objet,
        'title': "Modifier le matériel" if objet else "Nouveau matériel",
    })


@login_required(login_url='connexion')
@droit_requis('creer', SOUS_MENU_MATERIEL)
def materiel_create(request):
    return _formulaire_materiel(request)


@login_required(login_url='connexion')
@droit_requis('modifier', SOUS_MENU_MATERIEL)
def materiel_update(request, pk):
    return _formulaire_materiel(request, _materiel_ou_404(request, pk))


@login_required(login_url='connexion')
@droit_requis('supprimer', SOUS_MENU_MATERIEL)
def materiel_delete(request, pk):
    objet = _materiel_ou_404(request, pk)
    nb = objet.lignes_inventaire.count()
    if request.method == 'POST':
        try:
            objet.delete()
            messages.success(request, f"Matériel « {objet.designation} » supprimé.")
        except ProtectedError:
            messages.error(
                request,
                f"Suppression impossible : « {objet.designation} » figure dans {nb} ligne(s) d'inventaire. "
                "Désactivez-le à la place (case « Actif »).")
        return redirect('materiel_list')
    return render(request, 'materiel_confirm_delete.html', {'objet': objet, 'nb_lignes': nb})


# ---------------------------------------------------------------------------
# INVENTAIRES (base / avant / après)
# ---------------------------------------------------------------------------

def _contexte_type(type_slug):
    meta = TYPES[type_slug]
    return {'type_slug': type_slug, 'meta': meta}


@_droit_inventaire('lire')
def inventaire_list(request, type_slug):
    meta = _meta_ou_404(type_slug)
    eglise = eglise_de_saisie(request)
    qs = Inventaire.objects.filter(eglise=eglise, type_inventaire=meta['type']) if eglise \
        else Inventaire.objects.none()
    qs = qs.select_related('evenement')
    search = request.GET.get('search', '').strip()
    if search:
        qs = qs.filter(
            Q(libelle__icontains=search) | Q(responsable__icontains=search)
            | Q(evenement__nature_programmeActivite__icontains=search)
        )
    page = paginer(request, qs.order_by('-date_inventaire', '-id'))

    # Totaux par inventaire de la page : une seule requête pour toutes les lignes affichées.
    page.object_list = list(page.object_list)
    par_inventaire = {inv.pk: {'nb': 0, 'constate': 0} for inv in page.object_list}
    lignes = LigneInventaire.objects.filter(inventaire_id__in=list(par_inventaire)).values_list(
        'inventaire_id', 'quantite_constatee')
    for inv_id, constatee in lignes:
        t = par_inventaire[inv_id]
        t['nb'] += 1
        t['constate'] += constatee
    for inv in page.object_list:
        t = par_inventaire[inv.pk]
        inv.nb_lignes, inv.total_constate = t['nb'], t['constate']
        inv.ecart_total, inv.nb_ecarts = None, None
        if inv.a_un_ecart:  # seul l'inventaire APRÈS a un écart (après - avant)
            avec_ecart = [l.ecart for l in inv.lignes_avec_ecart() if l.ecart is not None]
            inv.ecart_total = sum(avec_ecart)
            inv.nb_ecarts = sum(1 for e in avec_ecart if e != 0)

    sous_menu = meta['sous_menu']
    return render(request, 'inventaire_list.html', {
        **_contexte_type(type_slug),
        'inventaires': page, 'search': search,
        'peut_creer': a_le_droit(request, 'creer', sous_menu),
        'peut_modifier': a_le_droit(request, 'modifier', sous_menu),
        'peut_supprimer': a_le_droit(request, 'supprimer', sous_menu),
        'title': meta['titre_pluriel'],
    })


@_droit_inventaire('lire')
def inventaire_detail(request, type_slug, pk):
    inv = _inventaire_ou_404(request, type_slug, pk)
    meta = TYPES[type_slug]
    lignes = inv.lignes_avec_ecart()
    avec_ecart = inv.a_un_ecart  # inventaire APRÈS uniquement

    total_constate = sum(l.quantite_constatee for l in lignes)
    # Totaux comparables : seulement les matériels comptés avant ET après.
    total_avant = sum(l.quantite_avant for l in lignes if l.ecart is not None)
    total_ecart = sum(l.ecart for l in lignes if l.ecart is not None)

    # Synthèse des écarts : manquants par motif (perte, casse, consommation...) et excédent.
    manquants = {code: 0 for code, _ in LigneInventaire.MOTIF_CHOICES}
    manquants['NON_PRECISE'] = 0
    excedent = 0
    nb_ecarts = 0
    for l in lignes:
        e = l.ecart
        if not avec_ecart or e is None or e == 0:
            continue
        nb_ecarts += 1
        if e < 0:
            manquants[l.motif_ecart or 'NON_PRECISE'] += -e
        else:
            excedent += e
    synthese = [(libelle, manquants[code]) for code, libelle in LigneInventaire.MOTIF_CHOICES]
    synthese.append(("Manquant sans motif précisé", manquants['NON_PRECISE']))

    inventaire_apres = None
    if inv.type_inventaire == Inventaire.TYPE_AVANT and inv.evenement_id:
        inventaire_apres = Inventaire.objects.filter(
            eglise=inv.eglise, type_inventaire=Inventaire.TYPE_APRES, evenement_id=inv.evenement_id,
        ).first()

    sous_menu = meta['sous_menu']
    return render(request, 'inventaire_detail.html', {
        **_contexte_type(type_slug),
        'objet': inv, 'lignes': lignes, 'avec_ecart': avec_ecart,
        'total_avant': total_avant, 'total_constate': total_constate,
        'total_ecart': total_ecart,
        'nb_ecarts': nb_ecarts, 'synthese': synthese, 'excedent': excedent,
        'inventaire_apres': inventaire_apres,
        'peut_modifier': a_le_droit(request, 'modifier', sous_menu),
        'title': f"{meta['titre']} - {inv.libelle}",
    })


@_droit_inventaire('creer')
def inventaire_create(request, type_slug):
    """Étape 1 : l'en-tête. À l'enregistrement, les lignes sont créées (pré-remplies) et on
    passe directement à la modification pour ajuster les quantités constatées."""
    meta = _meta_ou_404(type_slug)
    eglise = eglise_de_saisie(request)
    if eglise is None:
        messages.error(request, "Connectez-vous avec un compte rattaché à une église pour saisir un inventaire.")
        return redirect('inventaire_list', type_slug=type_slug)

    nouvel = Inventaire(eglise=eglise, type_inventaire=meta['type'])
    if request.method == 'POST':
        form = InventaireForm(request.POST, instance=nouvel, eglise=eglise, type_inventaire=meta['type'])
        if form.is_valid():
            with transaction.atomic():
                inv = form.save(commit=False)
                inv.eglise = eglise  # l'église et le type viennent du profil / de l'adresse
                inv.type_inventaire = meta['type']
                tracer_auteur(request, inv, creation=True)
                inv.save()
                nb = creer_lignes_initiales(inv)
            if nb:
                messages.success(
                    request,
                    f"« {inv.libelle} » créé avec {nb} ligne(s) pré-remplie(s) : "
                    "ajustez maintenant les quantités constatées.")
            else:
                messages.success(
                    request,
                    f"« {inv.libelle} » créé : ajoutez maintenant les lignes en choisissant le matériel.")
            return redirect('inventaire_update', type_slug=type_slug, pk=inv.pk)
    else:
        form = InventaireForm(instance=nouvel, eglise=eglise, type_inventaire=meta['type'])
    return render(request, 'inventaire_form.html', {
        **_contexte_type(type_slug),
        'form': form, 'objet': None, 'formset': None,
        'title': f"Nouveau : {meta['titre']}",
    })


@_droit_inventaire('modifier')
def inventaire_update(request, type_slug, pk):
    """Étape 2 (ou modification) : en-tête + lignes dans la même page."""
    meta = _meta_ou_404(type_slug)
    inv = _inventaire_ou_404(request, type_slug, pk)
    deja_comptes = list(inv.lignes.values_list('materiel_id', flat=True))
    kwargs_lignes = {'eglise': inv.eglise, 'materiels_exclus': deja_comptes}
    if meta['type'] == Inventaire.TYPE_APRES:
        # Après activité : le matériel proposé est celui de l'inventaire avant du même événement.
        avant = Inventaire.objects.filter(
            eglise=inv.eglise, type_inventaire=Inventaire.TYPE_AVANT, evenement_id=inv.evenement_id).first()
        if avant is not None:
            kwargs_lignes['materiels_autorises'] = list(avant.lignes.values_list('materiel_id', flat=True))
    FormSetLignes = (LigneInventaireFormSet if meta['type'] == Inventaire.TYPE_BASE
                     else LigneInventaireActiviteFormSet)
    queryset_lignes = inv.lignes.select_related('materiel')

    if request.method == 'POST':
        form = InventaireForm(request.POST, instance=inv, eglise=inv.eglise, type_inventaire=meta['type'])
        formset = FormSetLignes(
            request.POST, instance=inv, queryset=queryset_lignes, form_kwargs=kwargs_lignes)
        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                inv = form.save(commit=False)
                tracer_auteur(request, inv, creation=False)
                inv.save()
                formset.save()
            messages.success(request, f"« {inv.libelle} » enregistré avec succès.")
            return redirect('inventaire_detail', type_slug=type_slug, pk=inv.pk)
    else:
        form = InventaireForm(instance=inv, eglise=inv.eglise, type_inventaire=meta['type'])
        formset = FormSetLignes(instance=inv, queryset=queryset_lignes, form_kwargs=kwargs_lignes)
    # Inventaire APRÈS : chaque ligne affiche la quantité constatée AVANT (base de l'écart).
    avant_par_materiel = inv.quantites_avant() if inv.a_un_ecart else {}
    for lf in formset.forms:
        lf.quantite_avant = avant_par_materiel.get(lf.instance.materiel_id)
    return render(request, 'inventaire_form.html', {
        **_contexte_type(type_slug),
        'form': form, 'formset': formset, 'objet': inv,
        'avec_ecart': inv.a_un_ecart, 'avant_par_materiel': avant_par_materiel,
        'title': f"Modifier : {meta['titre']}",
    })


@_droit_inventaire('supprimer')
def inventaire_delete(request, type_slug, pk):
    inv = _inventaire_ou_404(request, type_slug, pk)
    # Un inventaire avant dont l'inventaire après existe ne se supprime pas : on supprime
    # d'abord l'inventaire après (sinon celui-ci perdrait son point de départ).
    bloque_par = None
    if inv.type_inventaire == Inventaire.TYPE_AVANT and inv.evenement_id:
        bloque_par = Inventaire.objects.filter(
            eglise=inv.eglise, type_inventaire=Inventaire.TYPE_APRES, evenement_id=inv.evenement_id,
        ).first()
    if request.method == 'POST':
        if bloque_par is not None:
            messages.error(
                request,
                f"Suppression impossible : l'inventaire après activité « {bloque_par.libelle} » en dépend. "
                "Supprimez-le d'abord.")
            return redirect('inventaire_detail', type_slug=type_slug, pk=inv.pk)
        libelle = inv.libelle
        inv.delete()
        messages.success(request, f"« {libelle} » supprimé.")
        return redirect('inventaire_list', type_slug=type_slug)
    return render(request, 'inventaire_confirm_delete.html', {
        **_contexte_type(type_slug),
        'objet': inv, 'nb_lignes': inv.lignes.count(), 'bloque_par': bloque_par,
        'title': "Confirmer la suppression",
    })


# ---------------------------------------------------------------------------
# États imprimables : avant, après, synthèse avec écarts
# ---------------------------------------------------------------------------

def _contexte_etat_inventaire(request, inv):
    return {
        'objet': inv, 'evenement': inv.evenement, 'eglise': inv.eglise,
        'edite_le': timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
        'edite_par': request.user.get_full_name() or request.user.get_username(),
    }


@_droit_inventaire('lire')
def inventaire_etat(request, type_slug, pk):
    """État d'UN inventaire (avant ou après, et aussi stock de référence)."""
    inv = _inventaire_ou_404(request, type_slug, pk)
    lignes = inv.lignes_avec_ecart()
    constate = sum(l.quantite_constatee for l in lignes)
    return render(request, 'inventaire_etat.html', {
        **_contexte_etat_inventaire(request, inv), 'synthese': False, 'type_slug': type_slug,
        'titre': TYPES[type_slug]['titre'], 'lignes': lignes, 'avec_ecart': inv.a_un_ecart,
        'total_avant': sum(l.quantite_avant for l in lignes if l.ecart is not None),
        'total_constate': constate,
        'total_ecart': sum(l.ecart for l in lignes if l.ecart is not None),
    })


@_droit_inventaire('lire')
def inventaire_synthese_etat(request, type_slug, pk):
    """Rapproche l'inventaire AVANT et l'inventaire APRÈS du même événement."""
    inv = _inventaire_ou_404(request, type_slug, pk)
    if not inv.evenement_id:
        raise Http404("La synthèse concerne les inventaires d'activité.")
    if not all(a_le_droit(request, 'lire', TYPES[s]['sous_menu']) for s in ('avant', 'apres')):
        messages.error(request, "Il faut le droit de lire les inventaires avant et après.")
        return redirect('accueil')
    paire = {i.type_inventaire: i for i in Inventaire.objects.filter(
        eglise=inv.eglise, evenement_id=inv.evenement_id)}
    avant, apres = paire.get(Inventaire.TYPE_AVANT), paire.get(Inventaire.TYPE_APRES)
    if not (avant and apres):
        messages.error(request, "La synthèse demande les deux inventaires (avant et après) de l'événement.")
        return redirect('inventaire_detail', type_slug, pk)

    par_materiel = {}
    for cle, inventaire in (('avant', avant), ('apres', apres)):
        for ligne in inventaire.lignes.select_related('materiel'):
            par_materiel.setdefault(ligne.materiel_id, {'materiel': ligne.materiel})[cle] = ligne

    lignes = sorted(par_materiel.values(), key=lambda l: l['materiel'].designation.lower())
    tot = {'avant': 0, 'apres': 0, 'manquant': 0, 'excedent': 0, 'nb_ecarts': 0, 'incomplets': 0}
    motifs = {}
    for l in lignes:
        a, b = l.get('avant'), l.get('apres')
        if not (a and b):
            # Compté dans un seul des deux : aucun écart ne peut être calculé.
            tot['incomplets'] += 1
            continue
        l['ecart'] = e = b.quantite_constatee - a.quantite_constatee
        tot['avant'] += a.quantite_constatee
        tot['apres'] += b.quantite_constatee
        if e:
            tot['nb_ecarts'] += 1
        if e < 0:
            tot['manquant'] += -e
            motif = b.get_motif_ecart_display() or "Motif non précisé"
            motifs[motif] = motifs.get(motif, 0) - e
        else:
            tot['excedent'] += e
    tot['net'] = tot['apres'] - tot['avant']
    return render(request, 'inventaire_etat.html', {
        **_contexte_etat_inventaire(request, inv), 'synthese': True, 'type_slug': type_slug,
        'titre': "Synthèse des inventaires avant / après activité",
        'avant': avant, 'apres': apres, 'lignes': lignes, 'tot': tot, 'motifs': sorted(motifs.items()),
    })
