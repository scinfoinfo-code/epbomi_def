# -*- coding: utf-8 -*-
"""
Conservation des fichiers uploadés (photos) en cas d'échec de validation.

Problème résolu :
Quand un formulaire échoue à la validation (ex : un autre champ est invalide),
un navigateur ne peut JAMAIS réafficher automatiquement un fichier dans un
<input type="file"> pour des raisons de sécurité — c'est une limitation du
HTML, pas un bug Django. Résultat : la photo sélectionnée disparaît et
l'utilisateur doit la re-choisir, même si elle n'était pour rien dans l'échec.

Solution :
1. Si le formulaire échoue et qu'un fichier a été envoyé, on le sauvegarde
   temporairement sur le disque (preserve_uploaded_file) et son chemin est
   renvoyé au template dans un champ caché.
2. Au prochain envoi du formulaire, si aucun nouveau fichier n'a été choisi
   mais qu'un chemin temporaire est présent, on réinjecte ce fichier dans
   request.FILES avant de valider le formulaire (restore_uploaded_file).
3. Une fois l'enregistrement réussi (ou si l'utilisateur choisit un autre
   fichier), le fichier temporaire est supprimé (cleanup_temp_file).
"""
import os
import uuid
from io import BytesIO

from django.core.files.storage import default_storage
from django.core.files.uploadedfile import InMemoryUploadedFile

from .securite import EXTENSIONS_PIECES, chemin_temp_valide

TEMP_UPLOAD_DIR = 'tmp_uploads'


def preserve_uploaded_file(request, field_name):
    """Sauvegarde temporairement le fichier envoyé pour field_name (si présent).
    Retourne le chemin relatif à stocker dans un champ caché, ou None."""
    f = request.FILES.get(field_name)
    if not f:
        return None
    ext = os.path.splitext(f.name)[1].lower()
    if ext not in EXTENSIONS_PIECES:
        return None  # extension non autorisée : on ne conserve rien sur le disque
    temp_path = f"{TEMP_UPLOAD_DIR}/{uuid.uuid4().hex}{ext}"
    return default_storage.save(temp_path, f)


def restore_uploaded_file(request, field_name, temp_path):
    """Si aucun nouveau fichier n'a été choisi pour field_name mais qu'un
    chemin temporaire existe (tentative précédente), le réinjecte dans
    request.FILES pour que le formulaire le valide comme si l'utilisateur
    venait de le sélectionner."""
    if field_name in request.FILES:
        return  # un nouveau fichier a été choisi : on ne touche à rien
    # Sécurité : le chemin vient d'un champ caché modifiable par l'utilisateur ; on
    # n'accepte QUE les fichiers temporaires générés par preserve_uploaded_file.
    if not chemin_temp_valide(temp_path) or not default_storage.exists(temp_path):
        return
    with default_storage.open(temp_path, 'rb') as fh:
        content = fh.read()
    request.FILES[field_name] = InMemoryUploadedFile(
        file=BytesIO(content),
        field_name=field_name,
        name=os.path.basename(temp_path),
        content_type='application/octet-stream',
        size=len(content),
        charset=None,
    )


def cleanup_temp_file(temp_path):
    """Supprime un fichier temporaire devenu inutile (succès ou remplacement)."""
    if chemin_temp_valide(temp_path) and default_storage.exists(temp_path):
        try:
            default_storage.delete(temp_path)
        except OSError:
            pass


# =========================================================================
# Diagramme circulaire (camembert) Hommes / Femmes pour le tableau de bord
# =========================================================================
def generer_diagramme_circulaire_sexe(nb_hommes, nb_femmes,
                                       titre="Répartition Hommes / Femmes"):
    """Génère un diagramme circulaire (camembert) illustrant la répartition
    Hommes / Femmes, à partir de deux effectifs.

    Utilise matplotlib pour dessiner le graphique en mémoire (aucun fichier
    n'est écrit sur le disque) et retourne directement les octets de
    l'image PNG obtenue, prêts à être envoyés dans une réponse HTTP ou
    encodés en base64 pour un affichage inline dans un template.

    Paramètres
    ----------
    nb_hommes : int
        Nombre d'hommes à représenter.
    nb_femmes : int
        Nombre de femmes à représenter.
    titre : str
        Titre affiché au-dessus du diagramme.

    Retour
    ------
    bytes
        Contenu binaire de l'image PNG générée. Si les deux effectifs sont
        nuls (aucune donnée), un diagramme "Aucune donnée" est retourné pour
        éviter une erreur matplotlib (division par zéro sur un camembert
        vide).
    """
    # Backend "Agg" : rendu image pur, sans interface graphique, indispensable
    # côté serveur (pas d'écran disponible dans un processus Django/gunicorn).
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    nb_hommes = max(int(nb_hommes or 0), 0)
    nb_femmes = max(int(nb_femmes or 0), 0)

    fig, ax = plt.subplots(figsize=(6, 5), facecolor='white')
    ax.set_facecolor('white')

    if nb_hommes == 0 and nb_femmes == 0:
        ax.text(0.5, 0.5, "Aucune donnée disponible",
                ha='center', va='center', fontsize=12, color='#5c7a83')
        ax.axis('off')
    else:
        effectifs = [nb_hommes, nb_femmes]
        labels = [f"Hommes ({nb_hommes})", f"Femmes ({nb_femmes})"]
        couleurs = ['#168cf0', '#f877b7']

        ax.pie(
            effectifs,
            colors=couleurs,
            autopct=lambda pct: f"{pct:.1f}%" if pct > 0 else '',
            pctdistance=0.68,
            startangle=90,
            wedgeprops={'edgecolor': 'white', 'linewidth': 2},
            textprops={'fontsize': 11, 'fontweight': 'bold', 'color': 'white'},
        )
        ax.axis('equal')  # cercle parfait, pas une ellipse
        ax.legend(
            labels,
            loc='lower center',
            bbox_to_anchor=(0.5, -0.08),
            ncol=2,
            frameon=False,
            fontsize=10,
            labelcolor='#013947',
        )

    ax.set_title(titre, fontsize=13, color='#013947', fontweight='bold')

    buffer = BytesIO()
    fig.savefig(buffer, format='png', bbox_inches='tight', dpi=120, transparent=False)
    plt.close(fig)
    buffer.seek(0)
    return buffer.getvalue()


def generer_diagramme_circulaire_sexe_base64(nb_hommes, nb_femmes,
                                              titre="Répartition Hommes / Femmes"):
    """Variante pratique de `generer_diagramme_circulaire_sexe` qui retourne
    directement une chaîne encodée en base64 (data URI), directement
    utilisable dans un attribut src="..." d'une balise <img> côté template :

        <img src="data:image/png;base64,{{ diagramme_sexe_base64 }}">
    """
    import base64
    image_bytes = generer_diagramme_circulaire_sexe(nb_hommes, nb_femmes, titre)
    return base64.b64encode(image_bytes).decode('ascii')


def generer_diagramme_circulaire_sexe_svg(nb_hommes, nb_femmes):
    """Retourne un camembert SVG avec pourcentages et info-bulles."""
    import math

    nb_hommes = max(int(nb_hommes or 0), 0)
    nb_femmes = max(int(nb_femmes or 0), 0)
    total = nb_hommes + nb_femmes

    if total:
        taux_hommes = nb_hommes / total * 100
        taux_femmes = nb_femmes / total * 100
    else:
        taux_hommes = taux_femmes = 0

    centre_x, centre_y, rayon = 160, 105, 86

    def point(angle):
        radians = math.radians(angle)
        return centre_x + rayon * math.cos(radians), centre_y + rayon * math.sin(radians)

    def portion(debut, pourcentage, couleur, nom, effectif):
        if pourcentage <= 0:
            return ''
        fin = debut + pourcentage * 3.6
        x1, y1 = point(debut)
        x2, y2 = point(fin)
        grand_arc = 1 if pourcentage > 50 else 0
        milieu = debut + (fin - debut) / 2
        label_x = centre_x + 57 * math.cos(math.radians(milieu))
        label_y = centre_y + 57 * math.sin(math.radians(milieu)) + 4
        return f'''<path class="pie-slice" data-label="{nom}" data-value="{effectif}" d="M {centre_x} {centre_y} L {x1:.2f} {y1:.2f} A {rayon} {rayon} 0 {grand_arc} 1 {x2:.2f} {y2:.2f} Z" fill="{couleur}">
            <title>{nom} : {effectif} ({pourcentage:.1f}%)</title>
        </path>
        <text x="{label_x:.2f}" y="{label_y:.2f}" class="pie-label">{pourcentage:.1f}%</text>'''

    hommes_svg = portion(-90, taux_hommes, '#168cf0', 'Hommes', nb_hommes)
    femmes_svg = portion(-90 + taux_hommes * 3.6, taux_femmes, "#f877b7", 'Femmes', nb_femmes)
    return f'''<svg viewBox="0 0 320 220" role="img" aria-label="Répartition des membres par sexe" xmlns="http://www.w3.org/2000/svg">
    <style>
        .pie-slice {{ cursor: pointer; stroke: #ffffff; stroke-width: 2; transition: opacity .15s ease; }}
        .pie-slice:hover {{ opacity: .78; }}
        .pie-label {{ fill: #ffffff; font: 700 12px sans-serif; text-anchor: middle; pointer-events: none; }}
    </style>
    {hommes_svg}
    {femmes_svg}
</svg>'''


# =====================================================================
#  GÉNÉRATION DE RAPPORTS PDF (reportlab)
# =====================================================================

def generer_pdf_tableau(titre, entetes, lignes, sous_titre=None, resume=None,
                          filename="rapport.pdf", largeurs_colonnes=None):
    """Construit un PDF simple (titre + éventuel résumé + tableau) et
    renvoie une HttpResponse prête à être retournée par une vue.

    - titre : titre principal du rapport
    - sous_titre : texte optionnel affiché sous le titre (ex : période, église)
    - resume : liste de tuples (libellé, valeur) affichés en évidence avant
      le tableau (ex : totaux/statistiques)
    - entetes : liste des libellés de colonnes du tableau
    - lignes : liste de listes/tuples de valeurs (une par ligne)
    """
    from io import BytesIO
    from django.http import HttpResponse
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import cm
    from reportlab.platypus import (
        SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer,
    )
    from reportlab.lib.styles import getSampleStyleSheet

    buffer = BytesIO()
    orientation = landscape(A4) if entetes and len(entetes) > 5 else A4
    doc = SimpleDocTemplate(
        buffer, pagesize=orientation,
        leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.5 * cm, bottomMargin=1.5 * cm,
    )
    styles = getSampleStyleSheet()
    elements = []
    # Logo de l'église en tête de chaque état PDF (ignoré si le fichier est absent)
    try:
        from django.conf import settings
        from reportlab.platypus import Image
        chemin_logo = os.path.join(str(settings.MEDIA_ROOT), 'logoneutre.png')
        if os.path.exists(chemin_logo):
            logo = Image(chemin_logo, width=2.2 * cm, height=2.2 * cm)
            logo.hAlign = 'CENTER'
            elements.append(logo)
            elements.append(Spacer(1, 0.2 * cm))
    except Exception:
        pass  # le PDF reste généré même sans logo
    elements.append(Paragraph(titre, styles['Title']))
    if sous_titre:
        elements.append(Paragraph(sous_titre, styles['Normal']))
    elements.append(Spacer(1, 0.5 * cm))

    if resume:
        resume_data = [[str(libelle), str(valeur)] for libelle, valeur in resume]
        table_resume = Table(resume_data, colWidths=[8 * cm, 6 * cm])
        table_resume.setStyle(TableStyle([
            ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 10),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#cccccc')),
            ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#f0f4f8')),
        ]))
        elements.append(table_resume)
        elements.append(Spacer(1, 0.8 * cm))

    if entetes and lignes is not None:
        data = [entetes] + [[('' if v is None else str(v)) for v in ligne] for ligne in lignes]
        table = Table(data, colWidths=largeurs_colonnes, repeatRows=1)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1b3b5f')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 8),
            ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#bbbbbb')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f5f7fa')]),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ]))
        elements.append(table)
    elif not resume:
        elements.append(Paragraph("Aucune donnée pour cette période.", styles['Normal']))

    doc.build(elements)
    buffer.seek(0)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    return response


# =========================================================================
# Ancienneté (en années complètes) et enregistrement « sans erreur 500 »
# =========================================================================
import logging
import re as _re
from datetime import date as _date

from django.core.exceptions import FieldDoesNotExist
from django.db import DataError, IntegrityError, transaction
from django.utils import timezone

logger = logging.getLogger(__name__)


def annees_ecoulees(depuis, ref=None):
    """Nombre d'années COMPLÈTES écoulées entre `depuis` et aujourd'hui
    (ou `ref`). Sert à calculer l'ancienneté d'un pasteur à partir de sa
    date de prise de fonction. Retourne 0 si la date est vide ou future."""
    if not depuis:
        return 0
    ref = ref or _date.today()
    annees = ref.year - depuis.year - ((ref.month, ref.day) < (depuis.month, depuis.day))
    return max(annees, 0)


# ---------------------------------------------------------------------
#  TRAÇABILITÉ : « Enregistré par », « Créé par », « Modifié par »
#  Ces champs ne sont JAMAIS saisis ni affichés dans les formulaires : ils
#  sont remplis automatiquement, côté serveur, avec le nom de l'utilisateur
#  connecté. Une seule fonction sert à tous les modules (voir tracer_auteur).
# ---------------------------------------------------------------------
# Champs « auteur de la création » (selon les modèles)
CHAMPS_CREE_PAR = ('enregistre_par', 'cree_par', 'creerpar', 'auteur_crea')
# Champs « auteur de la dernière modification »
CHAMPS_MODIF_PAR = ('modif_par', 'modifierpar', 'auteur_modif')
# Champs « date de création » / « date de modification » non automatiques
CHAMPS_DATE_CREATION = ('cree_le', 'date_creation')
CHAMPS_DATE_MODIF = ('modifle', 'modifie_le', 'date_modif')


def nom_utilisateur_connecte(request):
    """Nom de l'utilisateur connecté (son identifiant de compte).
    Pour afficher le nom complet du profil à la place, remplacer par
    `request.user.profil.nom_affichage()`."""
    user = getattr(request, 'user', None)
    if user is not None and user.is_authenticated:
        return user.get_username()
    return ''


def tracer_auteur(request, instance, creation, nom=None):
    """Renseigne automatiquement les champs de traçabilité de `instance`
    (avant `save()`), sans toucher aux formulaires.

    - creation=True  : « Enregistré par » / « Créé par » ET « Modifié par »
      prennent le nom de l'utilisateur connecté (+ dates si le modèle les
      porte sans les gérer automatiquement) ;
    - creation=False : seuls « Modifié par » (et la date de modification)
      sont mis à jour ; l'auteur de la création n'est jamais écrasé.

    `nom` permet d'imposer un nom (ex. identification par session dans la
    saisie publique des invités). Les champs absents du modèle sont ignorés
    et le nom est tronqué à la longueur maximale de la colonne (aucune erreur
    500 possible pour un identifiant trop long).
    """
    nom = nom if nom is not None else nom_utilisateur_connecte(request)
    maintenant = timezone.now()

    def poser(champ, valeur):
        try:
            f = instance._meta.get_field(champ)
        except FieldDoesNotExist:
            return
        longueur = getattr(f, 'max_length', None)
        if isinstance(valeur, str) and longueur:
            valeur = valeur[:longueur]
        setattr(instance, champ, valeur)

    if creation:
        for champ in CHAMPS_CREE_PAR:
            poser(champ, nom)
        for champ in CHAMPS_DATE_CREATION:
            poser(champ, maintenant)
    for champ in CHAMPS_MODIF_PAR:
        poser(champ, nom)
    for champ in CHAMPS_DATE_MODIF:
        poser(champ, maintenant)
    return instance


def anciennete_texte(depuis, ref=None):
    """Ancienneté lisible : « 2 ans 9 mois », « 1 an », « 8 mois »,
    « 0 mois » (date vide ou future)."""
    if not depuis:
        return "0 mois"
    ref = ref or _date.today()
    total = (ref.year - depuis.year) * 12 + ref.month - depuis.month - (ref.day < depuis.day)
    total = max(total, 0)
    annees, mois = divmod(total, 12)
    parties = []
    if annees:
        parties.append(f"{annees} an{'s' if annees > 1 else ''}")
    if mois:
        parties.append(f"{mois} mois")
    return " ".join(parties) or "0 mois"


def sauvegarder_ou_signaler(form, instance):
    """Enregistre `instance` ; si la base refuse l'écriture (colonne NOT NULL,
    valeur trop longue, doublon...), on N'AFFICHE PAS la page d'erreur 500 :
    l'erreur est rattachée au formulaire (au champ concerné si on le
    retrouve) et la fonction retourne False pour réafficher la saisie.

    Usage dans une vue :
        if sauvegarder_ou_signaler(form, objet): ... redirect(...)
        else: ... render(...) du même formulaire
    """
    try:
        with transaction.atomic():
            instance.save()
        return True
    except (IntegrityError, DataError) as exc:
        logger.exception("Enregistrement refusé par la base : %s", exc)
        texte = str(exc)
        colonne = getattr(getattr(getattr(exc, '__cause__', None), 'diag', None), 'column_name', None)
        if not colonne:
            trouve = _re.search(r'column "([^"]+)"', texte) or _re.search(r'\.([a-z_A-Z0-9]+)$', texte.strip())
            colonne = trouve.group(1) if trouve else None
        champ = next(
            (f.name for f in instance._meta.concrete_fields if f.column == colonne and f.name in form.fields),
            None,
        )
        if 'null value' in texte or 'NOT NULL' in texte or 'not-null' in texte:
            message = "Ce champ est obligatoire."
        elif 'unique' in texte.lower() or 'duplicate' in texte.lower():
            message = "Cette valeur existe déjà."
        else:
            message = "Valeur invalide ou trop longue pour ce champ."
        if champ:
            form.add_error(champ, message)
        else:
            form.add_error(None, "Enregistrement impossible : un champ obligatoire est manquant ou invalide. Vérifiez la saisie.")
        return False


# ---------------------------------------------------------------------------
# Saisie en série des invités : mémorisation du programme
# ---------------------------------------------------------------------------
# Après chaque enregistrement d'un invité, le formulaire reste sur la page de
# saisie et conserve « Date du programme », « Nom du programme » et « Nature du
# programme » de la dernière saisie. La mémoire est vidée dès que l'utilisateur
# quitte la saisie (liste, autre page, nouvelle connexion) :
# voir OperateurAccessMiddleware.process_view et connexion_allusers.
CLE_SESSION_PROGRAMME = 'programme_invite_garde'


def memoriser_programme_invite(request, invite):
    """Garde en session les 3 champs « programme » de l'invité qui vient
    d'être enregistré (valable pour tout compte, quel que soit le profil)."""
    valeurs = {}
    d = getattr(invite, 'date_programme', None)
    if d:
        valeurs['date_programme'] = d.isoformat()
    for champ in ('nom_programme', 'natureprogramme'):
        v = getattr(invite, champ, None)
        # « Aucun » est la valeur de remplissage automatique : rien à conserver.
        if v and str(v).strip().lower() != 'aucun':
            valeurs[champ] = v
    request.session[CLE_SESSION_PROGRAMME] = valeurs


def oublier_programme_invite(request):
    """Vide la mémoire du programme (l'utilisateur quitte la saisie)."""
    request.session.pop(CLE_SESSION_PROGRAMME, None)


def programme_invite_initial(request):
    """Valeurs initiales du formulaire invité : le programme déjà saisi, ou
    {} si aucun enregistrement n'a encore été fait dans cette saisie."""
    valeurs = request.session.get(CLE_SESSION_PROGRAMME) or {}
    initial = {}
    for champ in ('nom_programme', 'natureprogramme'):
        if valeurs.get(champ):
            initial[champ] = valeurs[champ]
    if valeurs.get('date_programme'):
        try:
            initial['date_programme'] = _date.fromisoformat(valeurs['date_programme'])
        except (TypeError, ValueError):
            pass
    return initial

#====================Convertir chiffre en lettre ============================
UNITES = ["zéro", "un", "deux", "trois", "quatre", "cinq", "six", "sept",
          "huit", "neuf", "dix", "onze", "douze", "treize", "quatorze",
          "quinze", "seize"]
DIZAINES = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}


def _moins_de_100(n, final=True):
    if n < 17:
        return UNITES[n]
    if n < 20:
        return "dix-" + UNITES[n - 10]
    if n < 70:
        d, u = divmod(n, 10)
        if u == 0:
            return DIZAINES[d]
        if u == 1:
            return f"{DIZAINES[d]} et un"
        return f"{DIZAINES[d]}-{UNITES[u]}"
    if n < 80:
        if n == 71:
            return "soixante et onze"
        return "soixante-" + _moins_de_100(n - 60)
    if n == 80:
        return "quatre-vingts" if final else "quatre-vingt"
    return "quatre-vingt-" + _moins_de_100(n - 80)


def _moins_de_1000(n, final=True):
    c, r = divmod(n, 100)
    parts = []
    if c:
        if c == 1:
            parts.append("cent")
        else:
            parts.append(UNITES[c] + (" cents" if r == 0 and final else " cent"))
    if r:
        parts.append(_moins_de_100(r, final))
    return " ".join(parts)


def nombre_en_lettres(n):
    n = int(n)
    if n == 0:
        return "zéro"
    if n < 0:
        return "moins " + nombre_en_lettres(-n)

    parts = []
    for valeur, nom in [(10**9, "milliard"), (10**6, "million")]:
        q, n = divmod(n, valeur)
        if q:
            parts.append(f"{_moins_de_1000(q)} {nom}{'s' if q > 1 else ''}")

    q, n = divmod(n, 1000)
    if q:
        parts.append("mille" if q == 1 else f"{_moins_de_1000(q, final=False)} mille")
    if n:
        parts.append(_moins_de_1000(n))

    return " ".join(parts)