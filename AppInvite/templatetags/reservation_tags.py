# -*- coding: utf-8 -*-
"""Filtres de gabarit pour la réservation de salles (couleur selon la nature du programme)."""
from django import template

from AppInvite.couleurs_programme import couleur_nature, couleur_texte_pour

from AppInvite.models import ReservationSalle

register = template.Library()


@register.filter(name='couleur_nature')
def couleur_nature_filter(nature):
    """Couleur de fond (#RRGGBB) de la nature de programme."""
    return couleur_nature(nature)


@register.filter(name='texte_nature')
def texte_nature_filter(nature):
    """Couleur de texte lisible (noir ou blanc) sur le fond de la nature."""
    return couleur_texte_pour(couleur_nature(nature))


@register.filter(name='classe_statut')
def classe_statut(statut):
    """Classe CSS du badge de statut d'une demande."""
    return {
        'Validée': 'resa-statut-validee',
        'En attente': 'resa-statut-attente',
        'Refusée': 'resa-statut-refusee',
        'Reportée': 'resa-statut-reportee',
    }.get(statut, 'resa-statut-attente')
    

@register.filter
def libelle_etat_facturation(reservation):
    """Libellé de l'état imprimable de facturation."""
    if reservation.StatusDemande == ReservationSalle.STATUT_VALIDEE:
        return f"Facture : Occupation {reservation.nom_salle}"
    if reservation.StatusDemande == ReservationSalle.STATUT_EN_ATTENTE:
        return f"Proformat - Réservation en attente de validation"
    return ""

@register.filter
def climatisation(reservation):
    """Indique si la réservation inclut la climatisation."""
    if reservation.climatisation == "Oui":
        return "Climatisation : Oui"
    else:
        return "Climatisation : Non"
    