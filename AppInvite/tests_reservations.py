# -*- coding: utf-8 -*-
"""Tests du module Réservation de salles.
Lancer : python manage.py test AppInvite.tests_reservations
"""
from datetime import datetime, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .couleurs_programme import couleur_nature
from .models import (
    Eglise, OptionLocationSalle, PrixlocationdeBase, Profil, ReservationSalle,
    ReservationSalleOption, Tresorerie, TypeEntree,
)


def _eglise(nom="EGLISE RES"):
    return Eglise.objects.create(nom_eglise=nom, ville="V", quartier="Q", contact="0",
                                 cel_eglise="0", date_ouverture="2020-01-01")


def _compte(username, role, eglise):
    user = get_user_model().objects.create_user(username, password="x")
    Profil.objects.create(user=user, role=role, eglise=eglise, nom_complet=username)
    return user


def _dt(jour, h, m=0):
    """Datetime aware : jour = décalage en jours depuis le 1er du mois en cours."""
    base = timezone.localdate().replace(day=10) + timedelta(days=jour)
    return timezone.make_aware(datetime(base.year, base.month, base.day, h, m))


def _base(eglise, salle="Salle A", nature="Culte", prix_jour=Decimal('12500')):
    """Ligne de PrixlocationdeBase (salle + nature + prix par jour) d'une église."""
    base, _ = PrixlocationdeBase.objects.get_or_create(
        eglise=eglise, NomSalle=' '.join(salle.split()), NatureProgramme=nature,
        defaults={'PrixLocation_Jour': prix_jour})
    return base


def _resa(eglise, salle="Salle A", debut=None, fin=None, statut='En attente', **kw):
    """Réservation par défaut sur un jour, au tarif journalier de 12 500."""
    debut = debut or _dt(0, 8)
    fin = fin or _dt(0, 12)
    nature = kw.pop('nature', "Culte")
    base = _base(eglise, salle, nature, kw.pop('prix_jour', Decimal('12500')))
    return ReservationSalle(
        eglise=eglise, NomSalle=base, demandeur="Jean", NatureProgramme=nature,
        datedebut_programme=debut, datefin_programme=fin, StatusDemande=statut,
        AvanceVerse=kw.pop('avance', Decimal('0')),
        TotalPaye=kw.pop('total', 0), modif_par="tester", **kw)


class RegleSalleDisponibleTests(TestCase):
    def setUp(self):
        self.eglise = _eglise()

    def test_salle_deja_accordee_est_non_disponible(self):
        a = _resa(self.eglise, statut='Validée'); a.save()
        b = _resa(self.eglise, debut=_dt(0, 10), fin=_dt(0, 14))
        with self.assertRaisesMessage(ValidationError, "Salle non disponible"):
            b.save()
        self.assertEqual(ReservationSalle.objects.count(), 1)

    def test_creneaux_qui_se_touchent_ou_autre_salle_ou_autre_eglise_ok(self):
        _resa(self.eglise, statut='Validée').save()
        _resa(self.eglise, debut=_dt(0, 12), fin=_dt(0, 15)).save()             # bout à bout
        _resa(self.eglise, salle="Salle B").save()                              # autre salle
        _resa(_eglise("AUTRE"), statut='Validée').save()                        # autre église
        _resa(self.eglise, salle="  salle   a ", debut=_dt(1, 8), fin=_dt(1, 9)).save()  # autre jour
        self.assertEqual(ReservationSalle.objects.count(), 5)

    def test_nom_de_salle_insensible_a_la_casse_et_aux_espaces(self):
        _resa(self.eglise, statut='Validée').save()
        with self.assertRaises(ValidationError):
            _resa(self.eglise, salle="SALLE A").save()

    def test_demande_en_attente_n_occupe_pas_la_salle_mais_ne_peut_etre_validee_si_prise(self):
        _resa(self.eglise).save()
        _resa(self.eglise).save()                                  # 2 en attente : permis
        premiere, seconde = ReservationSalle.objects.order_by('pk')
        premiere.StatusDemande = 'Validée'; premiere.save()
        seconde.StatusDemande = 'Validée'
        with self.assertRaisesMessage(ValidationError, "Salle non disponible"):
            seconde.save()

    def test_refusee_ou_reportee_ne_sont_pas_controlees(self):
        _resa(self.eglise, statut='Validée').save()
        _resa(self.eglise, statut='Refusée').save()
        _resa(self.eglise, statut='Reportée').save()


class RegleDemandeValideeFigeeTests(TestCase):
    def setUp(self):
        self.eglise = _eglise()
        self.r = _resa(self.eglise, statut='Validée', total=Decimal('30000'))
        self.r.save()

    def test_modification_refusee(self):
        r = ReservationSalle.objects.get(pk=self.r.pk)
        r.demandeur = "Autre"
        with self.assertRaises(ValidationError):
            r.save()
        self.assertEqual(ReservationSalle.objects.get(pk=r.pk).demandeur, "Jean")

    def test_changement_de_statut_et_suppression_refuses(self):
        r = ReservationSalle.objects.get(pk=self.r.pk)
        r.StatusDemande = 'Refusée'
        with self.assertRaises(ValidationError):
            r.save()
        with self.assertRaises(ValidationError):
            ReservationSalle.objects.get(pk=r.pk).delete()
        self.assertTrue(ReservationSalle.objects.filter(pk=r.pk).exists())


class TresorerieTests(TestCase):
    def setUp(self):
        self.eglise = _eglise()

    def test_validation_verse_le_total_paye_en_entree(self):
        r = _resa(self.eglise, prix_jour=Decimal('50000'), total=Decimal('35000')); r.save()
        self.assertEqual(Tresorerie.objects.count(), 0)          # en attente : rien en trésorerie
        r.StatusDemande = 'Validée'; r.save()
        m = Tresorerie.objects.get()
        self.assertEqual((m.entree, m.depense, m.eglise_id), (Decimal('35000'), 0, self.eglise.pk))
        self.assertEqual(m.type_entree.libelle, "Location de salle")
        self.assertEqual(m.date, timezone.localdate())
        r.refresh_from_db()
        self.assertEqual(r.mouvement_id, m.pk)
        self.assertEqual(r.reste_a_payer, Decimal('15000'))
        self.assertTrue(m.est_reservation_salle)

    def test_total_paye_est_au_moins_l_avance_et_une_seule_ligne(self):
        r = _resa(self.eglise, statut='Validée', prix_jour=Decimal('25000'),
                   avance=Decimal('20000')); r.save()             # total vide -> = avance 20000
        self.assertEqual(Tresorerie.objects.get().entree, Decimal('20000'))
        self.assertEqual(Tresorerie.objects.count(), 1)

    def test_rien_encaisse_rien_en_tresorerie(self):
        _resa(self.eglise, statut='Validée', avance=0).save()
        self.assertEqual(Tresorerie.objects.count(), 0)

    def test_montants_incoherents_refuses(self):
        r = _resa(self.eglise, prix_jour=Decimal('250'), avance=Decimal('2000'))
        with self.assertRaises(ValidationError):
            r.full_clean()


class VuesTests(TestCase):
    def setUp(self):
        from .outils_tests import installer_menus_et_droits
        installer_menus_et_droits()
        self.eglise = _eglise()
        self.admin = _compte("adm", Profil.ROLE_ADMIN_EGLISE, self.eglise)
        self.fin = _compte("fin", Profil.ROLE_UTILISATEUR_FINANCIER, self.eglise)
        self.adminfin = _compte("af", Profil.ROLE_ADMIN_FINANCIER, None)
        self.lecture = _compte("lec", Profil.ROLE_UTILISATEUR_EGLISE, self.eglise)
        self.autre = _compte("autre", Profil.ROLE_ADMIN_EGLISE, _eglise("AUTRE EGLISE"))
        self.base_mariage = _base(self.eglise, "Grande salle", "Mariage", Decimal('25000'))

    def donnees(self, **kw):
        d = {
            'demandeur': 'Marie', 'salle': 'Grande salle', 'date_reservation': timezone.localdate().strftime('%d/%m/%Y'),
            'datedebut_programme': _dt(0, 8).strftime('%Y-%m-%dT%H:%M'),
            'datefin_programme': _dt(0, 12).strftime('%Y-%m-%dT%H:%M'),
            'NatureProgramme': 'Mariage', 'AvanceVerse': '10 000', 'TotalPaye': '',
            'observation': '', 'StatusDemande': 'En attente',
        }
        d.update(kw)
        return d

    def test_crud_complet_par_admin_eglise(self):
        self.client.force_login(self.admin)
        rep = self.client.post(reverse('reservation_salle_create'), self.donnees())
        r = ReservationSalle.objects.get()
        self.assertRedirects(rep, reverse('reservation_salle_detail', args=[r.pk]))
        self.assertEqual((r.PrixLocation, r.AvanceVerse, r.TotalPaye, r.reste_a_payer),
                         (25000, 10000, 10000, 15000))
        self.assertEqual(r.enregistre_par, 'adm')
        self.assertContains(self.client.get(reverse('reservation_salle_list')), 'Grande salle')
        self.client.post(reverse('reservation_salle_update', args=[r.pk]), self.donnees(demandeur='Paul'))
        r.refresh_from_db(); self.assertEqual((r.demandeur, r.modif_par), ('Paul', 'adm'))
        self.client.post(reverse('reservation_salle_delete', args=[r.pk]))
        self.assertEqual(ReservationSalle.objects.count(), 0)

    def test_climatisation_disponible_dans_formulaire_et_reservation(self):
        self.base_mariage.Climatisation = 'Oui'
        self.base_mariage.save(update_fields=['Climatisation'])
        self.client.force_login(self.admin)

        formulaire = self.client.get(reverse('reservation_salle_create'))
        self.assertContains(formulaire, 'id="id_climatisation"')
        self.assertContains(formulaire, '"climatisation": "Oui"')

        rep = self.client.post(reverse('reservation_salle_create'), self.donnees())
        reservation = ReservationSalle.objects.get()
        self.assertRedirects(rep, reverse('reservation_salle_detail', args=[reservation.pk]))
        self.assertEqual(reservation.climatisation, 'Oui')
        self.assertContains(self.client.get(reverse('reservation_salle_detail', args=[reservation.pk])), 'Oui')

    def test_reservation_choisit_le_tarif_de_climatisation_correspondant(self):
        tarif_avec_climatisation = PrixlocationdeBase.objects.create(
            eglise=self.eglise, NomSalle='Grande salle', NatureProgramme='Mariage',
            Climatisation='Oui', PrixLocation_Jour=Decimal('50000'),
        )
        self.client.force_login(self.admin)
        formulaire = self.client.get(reverse('reservation_salle_create'))
        self.assertContains(formulaire, '"climatisation": "Oui"')
        self.assertContains(formulaire, '"climatisation_label": "Oui"')

        sans_choix = self.client.post(reverse('reservation_salle_create'), self.donnees())
        self.assertContains(sans_choix, 'Choisissez la climatisation')
        self.assertEqual(ReservationSalle.objects.count(), 0)

        rep = self.client.post(
            reverse('reservation_salle_create'), self.donnees(climatisation='Oui'))
        reservation = ReservationSalle.objects.get()
        self.assertRedirects(rep, reverse('reservation_salle_detail', args=[reservation.pk]))
        self.assertEqual(reservation.NomSalle_id, tarif_avec_climatisation.pk)
        self.assertEqual(reservation.PrixJour, Decimal('50000'))

    def test_message_salle_non_disponible_dans_le_formulaire(self):
        _resa(self.eglise, salle="Grande salle", statut='Validée').save()
        self.client.force_login(self.admin)
        rep = self.client.post(reverse('reservation_salle_create'), self.donnees())
        self.assertContains(rep, "Salle non disponible")
        self.assertEqual(ReservationSalle.objects.count(), 1)

    def test_validation_par_bouton_puis_figee_et_tresorerie(self):
        self.client.force_login(self.admin)
        r = _resa(self.eglise, total=Decimal('25000')); r.save()
        rep = self.client.post(reverse('reservation_salle_statut', args=[r.pk]), {'statut': 'Validée'}, follow=True)
        self.assertContains(rep, "ajoutés à la trésorerie")
        r.refresh_from_db()
        self.assertEqual((r.StatusDemande, r.ValiderPar), ('Validée', 'adm'))
        self.assertEqual(Tresorerie.objects.get().entree, 25000)
        # modification / suppression / changement de statut : refusés
        rep = self.client.post(reverse('reservation_salle_update', args=[r.pk]), self.donnees(), follow=True)
        self.assertContains(rep, "ne peut plus être modifiée")
        self.client.post(reverse('reservation_salle_delete', args=[r.pk]))
        self.client.post(reverse('reservation_salle_statut', args=[r.pk]), {'statut': 'Refusée'})
        r.refresh_from_db(); self.assertEqual(r.StatusDemande, 'Validée')
        # la ligne de trésorerie générée est protégée
        m = Tresorerie.objects.get()
        self.client.post(reverse('tresorerie_delete', args=[m.pk]))
        self.assertEqual(Tresorerie.objects.count(), 1)

    def test_validation_refusee_si_salle_prise(self):
        r = _resa(self.eglise, debut=_dt(0, 9)); r.save()          # en attente d'abord
        _resa(self.eglise, statut='Validée').save()                # puis une autre est accordée
        self.client.force_login(self.admin)
        rep = self.client.post(reverse('reservation_salle_statut', args=[r.pk]), {'statut': 'Validée'}, follow=True)
        self.assertContains(rep, "Salle non disponible")
        r.refresh_from_db(); self.assertEqual(r.StatusDemande, 'En attente')

    def test_utilisateur_financier_cree_en_attente_mais_ne_statue_pas(self):
        self.client.force_login(self.fin)
        self.client.post(reverse('reservation_salle_create'), self.donnees(StatusDemande='Validée'))
        r = ReservationSalle.objects.get()
        self.assertEqual(r.StatusDemande, 'En attente')            # champ statut ignoré pour lui
        for nom in ('reservation_salle_update', 'reservation_salle_delete', 'reservation_salle_statut'):
            rep = self.client.post(reverse(nom, args=[r.pk]), {'statut': 'Validée'})
            self.assertEqual(rep.status_code, 302)
        r.refresh_from_db(); self.assertEqual(r.StatusDemande, 'En attente')
        self.assertEqual(self.client.get(reverse('reservation_salle_list')).status_code, 200)

    def test_cloisonnement_des_eglises_et_roles(self):
        r = _resa(self.eglise); r.save()
        self.client.force_login(self.autre)
        self.assertEqual(self.client.get(reverse('reservation_salle_detail', args=[r.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('reservation_salle_statut', args=[r.pk]), {'statut': 'Validée'}).status_code, 404)
        self.client.force_login(self.lecture)                       # lecture seule : pas de finance
        rep = self.client.get(reverse('reservation_salle_list'))
        self.assertEqual(rep.status_code, 302)
        self.client.force_login(self.adminfin)                      # admin-financier : lecture globale
        self.assertEqual(self.client.get(reverse('reservation_salle_detail', args=[r.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('reservation_salle_create')).status_code, 302)

    def test_disponibilite_json(self):
        _resa(self.eglise, statut='Validée').save()
        self.client.force_login(self.admin)
        base_a = PrixlocationdeBase.objects.get(eglise=self.eglise, NomSalle='Salle A')
        base_b = _base(self.eglise, "Salle B")
        p = {'base': base_a.pk, 'debut': _dt(0, 9).strftime('%Y-%m-%dT%H:%M'), 'fin': _dt(0, 11).strftime('%Y-%m-%dT%H:%M')}
        d = self.client.get(reverse('reservation_salle_disponibilite'), p).json()
        self.assertFalse(d['disponible']); self.assertIn("Salle non disponible", d['message'])
        p['base'] = base_b.pk
        self.assertTrue(self.client.get(reverse('reservation_salle_disponibilite'), p).json()['disponible'])

    def test_etats_et_recapitulatif(self):
        a = _resa(self.eglise, statut='Validée', total=Decimal('30000'), nature="Culte"); a.save()
        _resa(self.eglise, salle="Salle B", debut=_dt(1, 14), fin=_dt(2, 10), nature="Mariage").save()
        _resa(self.eglise, salle="Salle B", debut=_dt(1, 15), fin=_dt(1, 17), nature="Atelier").save()  # chevauche
        self.client.force_login(self.admin)
        mois = {'date_debut': _dt(-9, 0).strftime('%d/%m/%Y'), 'date_fin': _dt(20, 0).strftime('%d/%m/%Y')}
        rep = self.client.get(reverse('reservation_salle_planning_etat'), mois)
        self.assertContains(rep, "PLANNING DES DEMANDES"); self.assertContains(rep, "Salle B")
        rep = self.client.get(reverse('reservation_salle_financier_etat'), {})
        self.assertContains(rep, "ÉTAT FINANCIER"); self.assertContains(rep, "Conforme")
        self.assertEqual(rep.context['totaux']['total'], 30000)
        self.assertEqual(rep.context['entrees_tresorerie'], 30000)
        rep = self.client.get(reverse('reservation_salle_recap'), mois)
        self.assertEqual(rep.status_code, 200)
        self.assertContains(rep, couleur_nature("Culte")); self.assertContains(rep, couleur_nature("Mariage"))
        salle_b = [l for l in rep.context['lignes'] if l['salle'] == 'Salle B'][0]
        self.assertEqual(sorted(b['voie'] for b in salle_b['barres']), [0, 1])   # superposées sur 2 voies
        # période absurde / très longue : pas d'erreur
        self.assertEqual(self.client.get(reverse('reservation_salle_recap'),
                                         {'date_debut': '01/01/2020', 'date_fin': '31/12/2030'}).status_code, 200)
        self.assertEqual(self.client.get(reverse('reservation_salle_recap'), {'date_debut': 'zzz'}).status_code, 200)
        for role_user in (self.fin, self.adminfin):
            self.client.force_login(role_user)
            for nom in ('reservation_salle_planning_etat', 'reservation_salle_financier_etat', 'reservation_salle_recap'):
                self.assertEqual(self.client.get(reverse(nom)).status_code, 200, (role_user, nom))

    def test_couleurs_stables_par_nature(self):
        self.assertEqual(couleur_nature("Culte du dimanche"), couleur_nature("CULTE"))
        self.assertNotEqual(couleur_nature("Mariage"), couleur_nature("Culte"))
        self.assertEqual(couleur_nature("Truc spécial"), couleur_nature("truc  spécial "))


class CalculPrixTests(TestCase):
    """Prix journalier hérité ; montant salle = tarif journalier x jours calendaires."""

    def setUp(self):
        self.eglise = _eglise()
        self.base = _base(self.eglise, "Salle A", "Culte", Decimal('12500'))

    def _creer(self, debut, fin, **kw):
        r = ReservationSalle(
            eglise=self.eglise, NomSalle=self.base, demandeur="Jean", NatureProgramme="Culte",
            datedebut_programme=debut, datefin_programme=fin, modif_par="tester", **kw)
        r.save()
        return r

    def test_heures_indicatives_et_montant_journalier(self):
        r = self._creer(_dt(0, 8), _dt(0, 10, 30))
        self.assertEqual((r.PrixJour, r.HeuresTotales, r.PrixLocation),
                         (Decimal('12500'), Decimal('2.50'), Decimal('12500.00')))
        self.assertEqual(r.reste_a_payer, Decimal('12500.00'))

    def test_programme_sur_plusieurs_jours(self):
        r = self._creer(_dt(0, 20), _dt(1, 8))                      # 12 h
        self.assertEqual((r.HeuresTotales, r.PrixLocation), (Decimal('12.00'), Decimal('25000.00')))

    def test_le_montant_saisi_est_ignore_et_recalcule(self):
        r = self._creer(_dt(0, 8), _dt(0, 9), PrixLocation=Decimal('999'))
        self.assertEqual(r.PrixLocation, Decimal('12500.00'))

    def test_avance_superieure_au_montant_total_refusee(self):
        r = ReservationSalle(
            eglise=self.eglise, NomSalle=self.base, demandeur="Jean", NatureProgramme="Culte",
            datedebut_programme=_dt(0, 8), datefin_programme=_dt(0, 9), AvanceVerse=Decimal('13000'))
        with self.assertRaises(ValidationError):
            r.full_clean()

    def test_modifier_le_prix_de_base_est_repris_tant_que_non_validee(self):
        r = self._creer(_dt(0, 8), _dt(0, 10))
        self.base.PrixLocation_Jour = Decimal('20000'); self.base.save()
        r = ReservationSalle.objects.get(pk=r.pk)
        r.demandeur = "Paul"; r.save()
        self.assertEqual((r.PrixJour, r.PrixLocation), (Decimal('20000'), Decimal('20000.00')))

    def test_validation_garde_le_prix_deja_enregistre(self):
        r = self._creer(_dt(0, 8), _dt(0, 10))                      # 25 000
        self.base.PrixLocation_Jour = Decimal('30000'); self.base.save()
        r = ReservationSalle.objects.get(pk=r.pk)
        r._garder_prix = True
        r.StatusDemande = 'Validée'; r.save()
        self.assertEqual((r.PrixJour, r.PrixLocation), (Decimal('12500'), Decimal('12500.00')))

    def test_salle_d_une_autre_eglise_refusee(self):
        autre = _base(_eglise("AUTRE"), "Salle X", "Culte")
        r = ReservationSalle(
            eglise=self.eglise, NomSalle=autre, demandeur="Jean", NatureProgramme="Culte",
            datedebut_programme=_dt(0, 8), datefin_programme=_dt(0, 9))
        with self.assertRaises(ValidationError):
            r.full_clean()

    def test_supprimer_un_prix_utilise_est_refuse(self):
        from django.db.models.deletion import ProtectedError
        self._creer(_dt(0, 8), _dt(0, 9))
        with self.assertRaises(ProtectedError):
            self.base.delete()
        self.assertEqual(ReservationSalle.objects.count(), 1)

    def test_conflit_entre_natures_differentes_de_la_meme_salle(self):
        self._creer(_dt(0, 8), _dt(0, 12), StatusDemande='Validée')
        mariage = _base(self.eglise, "salle  a", "Mariage")
        r = ReservationSalle(
            eglise=self.eglise, NomSalle=mariage, demandeur="Marie", NatureProgramme="Mariage",
            datedebut_programme=_dt(0, 10), datefin_programme=_dt(0, 11))
        with self.assertRaisesMessage(ValidationError, "Salle non disponible"):
            r.save()


class FormulaireReservationPrixTests(TestCase):
    def setUp(self):
        from .outils_tests import installer_menus_et_droits
        installer_menus_et_droits()
        self.eglise = _eglise()
        self.admin = _compte("adm", Profil.ROLE_ADMIN_EGLISE, self.eglise)
        self.base = _base(self.eglise, "Grande salle", "Mariage", Decimal('25000'))
        _base(self.eglise, "Grande salle", "Culte", Decimal('10000'))
        _base(_eglise("AUTRE"), "Salle X", "Culte", Decimal('1'))

    def donnees(self, **kw):
        d = {
            'demandeur': 'Marie', 'salle': 'Grande salle', 'NatureProgramme': 'Mariage',
            'date_reservation': timezone.localdate().strftime('%d/%m/%Y'),
            'datedebut_programme': _dt(0, 8).strftime('%Y-%m-%dT%H:%M'),
            'datefin_programme': _dt(0, 10, 30).strftime('%Y-%m-%dT%H:%M'),
            'AvanceVerse': '10 000', 'TotalPaye': '', 'observation': '', 'StatusDemande': 'En attente',
        }
        d.update(kw)
        return d

    def test_la_reservation_herite_du_prix_de_la_salle_et_de_la_nature(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('reservation_salle_create'), self.donnees())
        r = ReservationSalle.objects.get()
        self.assertEqual(r.NomSalle_id, self.base.pk)
        self.assertEqual((r.PrixJour, r.HeuresTotales, r.PrixLocation, r.reste_a_payer),
                         (Decimal('25000'), Decimal('2.50'), Decimal('25000.00'), Decimal('15000.00')))
        r2 = self.client.post(reverse('reservation_salle_create'), self.donnees(
            NatureProgramme='Culte', datedebut_programme=_dt(3, 8).strftime('%Y-%m-%dT%H:%M'),
            datefin_programme=_dt(3, 10).strftime('%Y-%m-%dT%H:%M')))
        culte = ReservationSalle.objects.exclude(pk=r.pk).get()
        self.assertEqual((culte.PrixJour, culte.PrixLocation), (Decimal('10000'), Decimal('10000.00')))

    def test_formulaire_affiche_le_prix_journalier_modifiable(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse('reservation_salle_create'))
        self.assertContains(page, 'id="id_prix_jour"')
        self.assertContains(page, 'id="id_heures_totales"')
        self.assertContains(page, 'id="id_montant_total"')
        self.assertContains(page, '"prix_jour": "25000.00"')
        self.assertNotContains(page, 'Salle X')                    # jamais les salles d'une autre église

    def test_prix_journalier_negocie_est_enregistre_et_repris_a_la_modification(self):
        self.client.force_login(self.admin)
        rep = self.client.post(
            reverse('reservation_salle_create'),
            self.donnees(prix_jour='30 000', prix_jour_modifie='on'),
        )
        reservation = ReservationSalle.objects.get()
        self.assertRedirects(rep, reverse('reservation_salle_detail', args=[reservation.pk]))
        self.assertEqual(
            (reservation.PrixJour, reservation.PrixJourModifie, reservation.MontantSalle),
            (Decimal('30000'), True, Decimal('30000.00')),
        )

        self.base.PrixLocation_Jour = Decimal('35000')
        self.base.save()
        self.client.post(
            reverse('reservation_salle_update', args=[reservation.pk]),
            self.donnees(prix_jour='30 000', prix_jour_modifie='on'),
        )
        reservation.refresh_from_db()
        self.assertEqual((reservation.PrixJour, reservation.MontantSalle),
                         (Decimal('30000'), Decimal('30000.00')))

    def test_combinaison_sans_prix_refusee(self):
        self.client.force_login(self.admin)
        rep = self.client.post(reverse('reservation_salle_create'), self.donnees(NatureProgramme='Culte', salle='Salle X'))
        self.assertEqual(ReservationSalle.objects.count(), 0)
        self.assertEqual(rep.status_code, 200)

    def test_modification_conserve_la_salle_et_recalcule(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('reservation_salle_create'), self.donnees())
        r = ReservationSalle.objects.get()
        page = self.client.get(reverse('reservation_salle_update', args=[r.pk]))
        self.assertContains(page, 'value="25 000"')
        self.client.post(reverse('reservation_salle_update', args=[r.pk]), self.donnees(
            datefin_programme=_dt(0, 12).strftime('%Y-%m-%dT%H:%M')))
        r.refresh_from_db()
        self.assertEqual((r.HeuresTotales, r.PrixLocation), (Decimal('4.00'), Decimal('25000.00')))

    def test_option_et_montant_salle_modifiable_sont_factures(self):
        option = OptionLocationSalle.objects.create(
            eglise=self.eglise, libelle='Sono', prix_Jour=Decimal('5000'),
        )
        self.client.force_login(self.admin)
        donnees = self.donnees(
            MontantSalle='70 000', montant_salle_modifie='true',
            **{f'selection_option_{option.pk}': 'on', f'prix_option_{option.pk}': '6 000'},
        )
        self.client.post(reverse('reservation_salle_create'), donnees)
        reservation = ReservationSalle.objects.get()
        ligne = ReservationSalleOption.objects.get(reservation=reservation)
        self.assertEqual((reservation.MontantSalle, reservation.PrixLocation),
                         (Decimal('70000'), Decimal('76000')))
        self.assertEqual((ligne.libelle, ligne.prix_jour, ligne.jours, ligne.total),
                         ('Sono', Decimal('6000'), 1, Decimal('6000.00')))
        option.prix_Jour = Decimal('9000')
        option.save()
        suppression = self.client.post(
            reverse('option_location_delete', args=[option.pk]), follow=True,
        )
        self.assertContains(suppression, "Suppression impossible")
        facture = self.client.get(reverse('reservation_salle_facture', args=[reservation.pk]))
        self.assertContains(facture, 'Sono')
        self.assertContains(facture, 'size: A4 portrait')
        self.assertContains(facture, 'alt="Logo EPBOMI"')
        self.assertContains(facture, 'EGLISE RES')
        self.assertContains(facture, 'Contact : 0 | Téléphone : 0')
        self.assertEqual(facture.context['r'].PrixLocation, Decimal('76000'))
        self.assertEqual(reservation.options_selectionnees.get().prix_jour, Decimal('6000'))

    def test_option_est_facturee_par_jours_calendaires_inclus(self):
        option = OptionLocationSalle.objects.create(
            eglise=self.eglise, libelle='Projecteur', prix_Jour=Decimal('2500'),
        )
        self.client.force_login(self.admin)
        self.client.post(reverse('reservation_salle_create'), self.donnees(
            datedebut_programme=_dt(0, 20).strftime('%Y-%m-%dT%H:%M'),
            datefin_programme=_dt(1, 8).strftime('%Y-%m-%dT%H:%M'),
            **{f'selection_option_{option.pk}': 'on'},
        ))
        reservation = ReservationSalle.objects.get()
        ligne = reservation.options_selectionnees.get()
        self.assertEqual(ligne.jours, 2)
        self.assertEqual(reservation.PrixLocation, Decimal('55000.00'))


class OptionLocationCrudTests(TestCase):
    def setUp(self):
        from .outils_tests import installer_menus_et_droits
        installer_menus_et_droits()
        self.eglise = _eglise()
        self.admin = _compte("optadm", Profil.ROLE_ADMIN_EGLISE, self.eglise)
        self.fin = _compte("optfin", Profil.ROLE_UTILISATEUR_FINANCIER, self.eglise)
        self.autre_eglise = _eglise("AUTRE OPTION")
        self.autre = _compte("optautre", Profil.ROLE_ADMIN_EGLISE, self.autre_eglise)

    def test_crud_option_et_cloisonnement_par_eglise(self):
        self.client.force_login(self.admin)
        rep = self.client.post(reverse('option_location_create'), {
            'libelle': 'Sono', 'prix_Jour': '15 000',
        })
        self.assertRedirects(rep, reverse('option_location_list'))
        option = OptionLocationSalle.objects.get()
        self.assertEqual((option.eglise_id, option.prix_Jour, option.enregistre_par),
                         (self.eglise.pk, Decimal('15000'), 'optadm'))
        self.client.post(reverse('option_location_update', args=[option.pk]), {
            'libelle': 'Sonorisation', 'prix_Jour': '20 000',
        })
        option.refresh_from_db()
        self.assertEqual((option.libelle, option.prix_Jour), ('Sonorisation', Decimal('20000')))
        self.assertContains(self.client.get(reverse('option_location_list')), 'Sonorisation')
        self.client.force_login(self.autre)
        self.assertEqual(
            self.client.post(reverse('option_location_update', args=[option.pk]), {
                'libelle': 'Autre', 'prix_Jour': '1',
            }).status_code, 404,
        )
        self.assertNotContains(self.client.get(reverse('option_location_list')), 'Sonorisation')
        self.client.force_login(self.admin)
        self.client.post(reverse('option_location_delete', args=[option.pk]))
        self.assertFalse(OptionLocationSalle.objects.exists())

    def test_prix_negatif_refuse(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('option_location_create'), {
            'libelle': 'Sono', 'prix_Jour': '-5',
        })
        self.assertFalse(OptionLocationSalle.objects.exists())


class PrixLocationCrudTests(TestCase):
    def setUp(self):
        from .outils_tests import installer_menus_et_droits
        installer_menus_et_droits()
        self.eglise = _eglise()
        self.admin = _compte("adm", Profil.ROLE_ADMIN_EGLISE, self.eglise)
        self.fin = _compte("fin", Profil.ROLE_UTILISATEUR_FINANCIER, self.eglise)
        self.adminfin = _compte("af", Profil.ROLE_ADMIN_FINANCIER, None)
        self.autre = _compte("autre", Profil.ROLE_ADMIN_EGLISE, _eglise("AUTRE EGLISE"))
        self.lecture = _compte("lec", Profil.ROLE_UTILISATEUR_EGLISE, self.eglise)

    def donnees(self, **kw):
        d = {
            'NomSalle': 'Grande salle', 'Climatisation': 'Non',
            'NatureProgramme': 'Mariage', 'PrixLocation_Jour': '25 000',
        }
        d.update(kw)
        return d

    def test_crud_complet_par_admin_eglise(self):
        self.client.force_login(self.admin)
        rep = self.client.post(reverse('prix_location_create'), self.donnees(Climatisation='Oui'))
        self.assertRedirects(rep, reverse('prix_location_list'))
        p = PrixlocationdeBase.objects.get()
        self.assertEqual(
            (p.eglise_id, p.Climatisation, p.PrixLocation_Jour, p.enregistre_par),
            (self.eglise.pk, 'Oui', Decimal('25000'), 'adm'),
        )
        self.assertContains(self.client.get(reverse('prix_location_list')), 'Climatisation')
        self.assertContains(self.client.get(reverse('prix_location_list')), 'Oui')
        self.client.post(reverse('prix_location_update', args=[p.pk]), self.donnees(PrixLocation_Jour='30 000'))
        p.refresh_from_db()
        self.assertEqual((p.PrixLocation_Jour, p.modif_par), (Decimal('30000'), 'adm'))
        self.client.post(reverse('prix_location_delete', args=[p.pk]))
        self.assertEqual(PrixlocationdeBase.objects.count(), 0)

    def test_meme_salle_et_nature_acceptent_les_deux_climatisations(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('prix_location_create'), self.donnees())
        rep = self.client.post(reverse('prix_location_create'), self.donnees(
            NomSalle='  GRANDE  salle ', NatureProgramme='mariage'))
        self.assertContains(rep, "climatisation « Non »")
        self.assertEqual(PrixlocationdeBase.objects.count(), 1)

        rep = self.client.post(reverse('prix_location_create'), self.donnees(Climatisation='Oui'))
        self.assertRedirects(rep, reverse('prix_location_list'))
        self.assertEqual(PrixlocationdeBase.objects.count(), 2)

        rep = self.client.post(reverse('prix_location_create'), self.donnees(
            NomSalle='GRANDE salle', Climatisation='Oui'))
        self.assertContains(rep, "climatisation « Oui »")
        self.assertEqual(PrixlocationdeBase.objects.count(), 2)

        # La même salle reste également tarifable pour une autre nature.
        self.client.post(reverse('prix_location_create'), self.donnees(
            NatureProgramme='Culte', PrixLocation_Jour='10 000'))
        self.assertEqual(PrixlocationdeBase.objects.count(), 3)

    def test_suppression_refusee_si_utilise_par_une_reservation(self):
        self.client.force_login(self.admin)
        r = _resa(self.eglise); r.save()
        rep = self.client.post(reverse('prix_location_delete', args=[r.NomSalle_id]), follow=True)
        self.assertContains(rep, "Suppression impossible")
        self.assertTrue(PrixlocationdeBase.objects.filter(pk=r.NomSalle_id).exists())
        self.assertTrue(ReservationSalle.objects.filter(pk=r.pk).exists())

    def test_cloisonnement_et_droits(self):
        p = _base(self.eglise, "Salle A", "Culte")
        self.client.force_login(self.autre)                          # autre église : introuvable
        self.assertEqual(self.client.post(reverse('prix_location_update', args=[p.pk]), self.donnees()).status_code, 404)
        self.assertEqual(self.client.post(reverse('prix_location_delete', args=[p.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse('prix_location_list')), 'Salle A')
        self.client.force_login(self.fin)                            # financier : lecture seule
        self.assertContains(self.client.get(reverse('prix_location_list')), 'Salle A')
        for nom, args in (('prix_location_create', []), ('prix_location_update', [p.pk]), ('prix_location_delete', [p.pk])):
            self.assertEqual(self.client.post(reverse(nom, args=args), self.donnees()).status_code, 302)
        self.assertEqual(PrixlocationdeBase.objects.get().PrixLocation_Jour, Decimal('12500'))
        self.client.force_login(self.adminfin)                       # admin-financier : lit toutes les églises
        self.assertContains(self.client.get(reverse('prix_location_list')), 'Salle A')
        self.assertEqual(self.client.get(reverse('prix_location_create')).status_code, 302)
        self.client.force_login(self.lecture)                        # pas de finance du tout
        self.assertEqual(self.client.get(reverse('prix_location_list')).status_code, 302)

    def test_prix_negatif_refuse(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('prix_location_create'), self.donnees(PrixLocation_Jour='-5'))
        self.assertEqual(PrixlocationdeBase.objects.count(), 0)
