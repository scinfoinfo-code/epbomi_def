# -*- coding: utf-8 -*-
"""
Couleur associée à la NATURE d'un programme (réservation de salle).

La nature est un texte libre (« Culte », « Mariage », « Réunion de cellule »…).
Pour que la même nature ait TOUJOURS la même couleur (d'un mois à l'autre, d'un
écran à l'autre) sans table de configuration :

  1. si le texte contient un mot-clé connu (culte, mariage, baptême…), la
     couleur de ce mot-clé est utilisée (voir MOTS_CLES) ;
  2. sinon une couleur est calculée à partir du texte lui-même (empreinte CRC32
     -> teinte HSL) : deux natures différentes obtiennent presque toujours deux
     couleurs différentes, et une même nature garde sa couleur à vie.

La comparaison ignore les accents, la casse et les espaces en trop.
"""
import colorsys
import unicodedata
import zlib

# (mots-clés, couleur de fond). Le premier groupe qui correspond l'emporte.
MOTS_CLES = (
    (('bapteme',), '#02AFD7'),                                   # bleu ciel de la charte
    (('culte', 'service', 'messe', 'office'), '#006987'),        # bleu foncé de la charte
    (('mariage', 'noces', 'fiancailles'), '#C2185B'),
    (('funerailles', 'obseques', 'deuil', 'veillee mortuaire'), '#495057'),
    (('reunion', 'assemblee', 'conseil', 'comite', 'bureau'), '#6F42C1'),
    (('formation', 'seminaire', 'atelier', 'cours', 'enseignement', 'ecole'), '#E8590C'),
    (('conference', 'convention', 'croisade', 'evangelisation', 'campagne'), '#2B8A3E'),
    (('concert', 'chorale', 'repetition', 'louange', 'musique'), '#9C6B00'),
    (('priere', 'veillee', 'retraite', 'intercession'), '#0CA678'),
    (('fete', 'anniversaire', 'celebration', 'reception', 'repas', 'kermesse'), '#D6336C'),
    (('examen', 'concours', 'evaluation'), '#4263EB'),
    (('mission', 'visite'), '#862E9C'),
)

COULEUR_PAR_DEFAUT = '#6C757D'


def normaliser(texte):
    """minuscules, sans accents, espaces simplifiés."""
    texte = unicodedata.normalize('NFD', str(texte or ''))
    texte = ''.join(c for c in texte if unicodedata.category(c) != 'Mn')
    return ' '.join(texte.lower().split())


def _hsl_vers_hex(teinte, saturation, luminosite):
    r, g, b = colorsys.hls_to_rgb(teinte / 360.0, luminosite, saturation)
    return '#{:02X}{:02X}{:02X}'.format(round(r * 255), round(g * 255), round(b * 255))


def couleur_texte_pour(fond):
    """Noir ou blanc selon la luminosité du fond (lisibilité du texte)."""
    fond = fond.lstrip('#')
    r, g, b = (int(fond[i:i + 2], 16) for i in (0, 2, 4))
    luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
    return '#1F2937' if luminance > 0.62 else '#FFFFFF'


def couleur_nature(nature):
    """Couleur de fond (« #RRGGBB ») de la nature de programme donnée."""
    cle = normaliser(nature)
    if not cle or cle == 'aucun':
        return COULEUR_PAR_DEFAUT
    mots = cle.split()
    for mots_cles, couleur in MOTS_CLES:
        for mot in mots_cles:
            # un mot-clé de plusieurs mots se cherche tel quel ; un mot seul se
            # cherche comme début de mot (« bapteme » -> « baptemes »).
            if (' ' in mot and mot in cle) or any(m.startswith(mot) for m in mots):
                return couleur
    teinte = zlib.crc32(cle.encode('utf-8')) % 360
    return _hsl_vers_hex(teinte, 0.62, 0.38)


def style_nature(nature):
    """Dict {fond, texte} prêt pour les gabarits."""
    fond = couleur_nature(nature)
    return {'fond': fond, 'texte': couleur_texte_pour(fond)}
