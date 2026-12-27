import re
from decimal import ROUND_HALF_UP, Decimal

from django import forms
from django.utils import timezone
from django.db import models, transaction
from django.db.models import Q
from django.contrib.auth.forms import PasswordChangeForm, UserCreationForm
from django.contrib.auth import get_user_model
from django.utils.safestring import mark_safe
from django.utils.html import escape
from AppInvite.models import (
    Affectation, AutorisationRole, ChronoPastoral, Deces, Discipline,
    Eglise, EgliseMaison, EnfantAdoptif, Invite, Membre,
    MinistereAuSeinEglise, MinistereDepartement, ParcoursMissionnaire,
    Pasteur, Profil, ResponsableDuChamp, Naissance, Mariage,
    EnfantProtege, EnfantLegitime, Visite, ChampsMission, SousMenu,
    code_cellule_validator, validate_optional_phone, validate_phone_max_digits,
    CoursBapteme, Baptise, Discipolat, SessionBapteme, SessionCoursBapteme, SessionDiscipolat, Tresorerie, TypeEntree, TypeSortie,
    Engagement, PersonneInscriteEngag, VersementPersonneEngag,
    ReservationSalle, OptionLocationSalle, PrixlocationdeBase,
    ProgrammeActivite, SainteCene, Culte,
    Materiel, Inventaire, LigneInventaire,
    TypeChampsMission, StationChampsMission, RegionChampsMission, ZoneChampsMission,
)
from .models import Invite
from datetime import date
from AppInvite.utils import annees_ecoulees, anciennete_texte
from django_select2.forms import Select2Widget, Select2MultipleWidget


class DatalistTextInput(forms.TextInput):
    """Champ texte associé à une <datalist> de suggestions.

    Permet de choisir une valeur existante dans la liste proposée (ville déjà
    utilisée, ...) tout en acceptant la saisie libre d'une toute nouvelle
    valeur qui n'y figure pas encore. Contrairement à un <select>, la valeur
    tapée n'est jamais bloquée par la liste de suggestions.
    """

    def __init__(self, choices=(), attrs=None):
        super().__init__(attrs)
        self.choices = list(choices)

    def render(self, name, value, attrs=None, renderer=None):
        attrs = {} if attrs is None else dict(attrs)
        list_id = f"{attrs.get('id', f'id_{name}')}_datalist"
        attrs['list'] = list_id
        attrs.setdefault('autocomplete', 'off')
        # Priorité au placeholder défini explicitement sur le widget (ex.
        # `DatalistTextInput(attrs={'placeholder': "..."})`) ; sinon message
        # générique par défaut. (Sans ce `self.attrs.get(...)`, un
        # placeholder personnalisé était toujours écrasé par le message
        # générique ci-dessous.)
        attrs.setdefault('placeholder', self.attrs.get('placeholder', 'Sélectionner ou saisir une nouvelle valeur...'))
        input_html = super().render(name, value, attrs, renderer)
        options_html = ''.join(
            f'<option value="{escape(choice)}">' for choice in self.choices if choice
        )
        datalist_html = f'<datalist id="{list_id}">{options_html}</datalist>'
        return mark_safe(f'{input_html}{datalist_html}')

class NomsEnMajusculesMixin:
    """Force en MAJUSCULES la saisie des noms et prénoms.

    Trois niveaux, pour que le résultat soit identique partout :
      1. affichage : `text-transform: uppercase` sur la zone de saisie ;
      2. saisie en direct : l'attribut `data-majuscule` est repris par
         `form-majuscules.js` (chargé par base.html) qui convertit pendant la
         frappe ;
      3. serveur : la valeur reçue est mise en majuscules AVANT validation,
         donc même sans JavaScript la base ne reçoit que des majuscules.

    Pour ajouter un champ nom/prénom : l'ajouter à NOMS_EN_MAJUSCULES.
    Seuls les champs texte sont concernés (jamais une liste déroulante).
    """

    NOMS_EN_MAJUSCULES = (
        # Invité / cours de baptême / baptisé / discipolat
        'nom_inv', 'prenoms_inv',
        # Membre
        'nom', 'prenoms',
        # Pasteur (et son épouse)
        'nom_pst', 'prenoms_pst', 'nom_prenoms_epouse',
        # Décès, discipline, enfants
        'nom_prenoms', 'nom_prenoms_enfadop', 'nom_prenoms_enfleg',
        # Naissance, mariage
        'nom_complet_enf', 'nom_complet_pr', 'nom_complet_mr',
        'nom_complet_fr', 'nom_complet_sr',
        # Responsable de cellule, responsable du champ, visiteur
        'nom_respo', 'nom_pasteur', 'identite_visiteur',
        # Comptes utilisateurs
        'last_name', 'first_name',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._appliquer_majuscules()

    # Champs texte (hors noms/prénoms) dont la PREMIÈRE lettre est forcée en
    # majuscule. Sont exclus : e-mail, téléphone, codes, numéros, mots de passe...
    # (par nom de champ, ou parce qu'ils portent un validateur de format).
    FRAGMENTS_SANS_PREMIERE_MAJUSCULE = (
        'mail', 'tel', 'whatsapp', 'url', 'code', 'username', 'password', 'passe',
        'num', 'plaque', 'matricule', 'iban', 'compte', 'registre', 'certificat',
        'cni', 'passeport', 'reference',
    )

    def _champs_premiere_majuscule(self, noms_majuscules):
        from django.core import validators as dj_validators
        neutres = (dj_validators.MaxLengthValidator, dj_validators.ProhibitNullCharactersValidator)
        retenus = []
        for nom, champ in self.fields.items():
            if champ is None or nom in noms_majuscules or nom in self.NOMS_EN_MAJUSCULES:
                continue
            if type(champ).__name__ != 'CharField':
                continue
            if not isinstance(champ.widget, (forms.TextInput, forms.Textarea)):
                continue
            if isinstance(champ.widget, forms.PasswordInput):
                continue
            if any(fragment in nom.lower() for fragment in self.FRAGMENTS_SANS_PREMIERE_MAJUSCULE):
                continue
            if any(not isinstance(v, neutres) for v in champ.validators):
                continue
            retenus.append(nom)
        return retenus

    def _appliquer_majuscules(self):
        noms = [
            nom for nom in self.NOMS_EN_MAJUSCULES
            if nom in self.fields
            and self.fields[nom] is not None
            and isinstance(self.fields[nom].widget, forms.TextInput)
        ]
        for nom in noms:
            attrs = self.fields[nom].widget.attrs
            attrs['data-majuscule'] = '1'
            attrs.setdefault('autocapitalize', 'characters')
            style = attrs.get('style', '')
            if 'text-transform' not in style:
                if style and not style.rstrip().endswith(';'):
                    style += ';'
                attrs['style'] = f"{style}text-transform:uppercase;"

        # Autres champs texte : première lettre en majuscule (le reste est laissé tel quel).
        premiere = self._champs_premiere_majuscule(noms)
        for nom in premiere:
            attrs = self.fields[nom].widget.attrs
            attrs['data-premiere-majuscule'] = '1'
            attrs.setdefault('autocapitalize', 'sentences')

        if self.is_bound and (noms or premiere):
            donnees = self.data.copy()
            for nom in noms:
                cle = self.add_prefix(nom)
                valeur = donnees.get(cle)
                if isinstance(valeur, str):
                    donnees[cle] = ' '.join(valeur.split()).upper()
            for nom in premiere:
                cle = self.add_prefix(nom)
                valeur = donnees.get(cle)
                if isinstance(valeur, str):
                    valeur = valeur.lstrip()
                    if valeur and valeur[0].islower() and len(valeur[0].upper()) == 1:
                        valeur = valeur[0].upper() + valeur[1:]
                    donnees[cle] = valeur
            self.data = donnees


class CustomUserCreationForm(UserCreationForm):
    eglise = forms.ModelChoiceField(
        queryset=Eglise.objects.none(), label="Église de rattachement",
        empty_label="Sélectionner une église",
    )
    password1 = forms.CharField(

        label="Mot de passe",
        strip=False,
        widget=forms.PasswordInput(attrs={'autocomplete':'new-password'}),
    )
    password2 = forms.CharField(
        label="Confirmer le mot de passe",
        widget=forms.PasswordInput(attrs={'autocomplete':'new-password', 'class': 'password-generator-field'}),
        strip=False,
    )
    
    class Meta(UserCreationForm.Meta):
        fields = UserCreationForm.Meta.fields

    class Media:
        js = ('AppInvite/password-generator.js',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['eglise'].queryset = Eglise.objects.order_by('nom_eglise')
        self.fields['password1'].widget.attrs['class'] = 'password-generator-field'
        self.fields['password1'].widget.attrs['class'] = 'password-generator-field'


def _champ_ministere(eglise, toutes=False):
    """Liste (avec recherche Select2) des ministères AU SEIN DE L'ÉGLISE de
    l'Admin_Eglise connecté.

    Seuls les ministères réellement enregistrés dans « Ministères au sein de
    l'église » (modèle MinistereAuSeinEglise) pour cette église sont proposés.

    Attention : Profil.ministere est une ForeignKey vers MinistereDepartement
    (la vue membres_visibles utilise profil.ministere.ministere_abrege). Le
    champ liste donc des MinistereDepartement, mais uniquement ceux qui sont
    rattachés à l'église via une ligne MinistereAuSeinEglise.
    """
    qs = MinistereDepartement.objects.none()
    aide = "Choisissez le ministère dont cet utilisateur saisira les membres."
    if toutes:
        # Gestionnaire global (Utilisateur / superutilisateur) : l'église est choisie dans
        # le même formulaire ; la cohérence ministère / église est vérifiée à l'enregistrement.
        qs = (
            MinistereDepartement.objects
            .filter(ministereauseineglise__isnull=False)
            .distinct()
            .order_by('designation_long')
        )
        aide = "Ministère de l'église choisie ci-dessus (profil Utilisateur ministère)."
    elif eglise is not None:
        qs = (
            MinistereDepartement.objects
            .filter(ministereauseineglise__eglise=eglise)
            .distinct()
            .order_by('designation_long')
        )
        if not qs.exists():
            aide = (
                "Aucun ministère n'est enregistré pour cette église : créez-le d'abord "
                "dans « Ministères au sein de l'église », puis revenez ici."
            )
    return forms.ModelChoiceField(
        queryset=qs, required=False, label='Ministère (profil Utilisateur ministère)',
        empty_label='— Sélectionner un ministère —', help_text=aide,
        widget=forms.Select(attrs={
            'id': 'profil-ministere',
            'data-placeholder': 'Rechercher un ministère...',
        }),
    )


class ProfilEgliseMixin:
    """Choix du profil, de l'église et du ministère d'un compte.

    * Admin église : crée dans SON église, parmi les profils créables par lui.
    * Gestionnaire global (Utilisateur / superutilisateur, `globale=True`) : choisit
      l'église de chaque compte et peut attribuer TOUS les profils."""

    def preparer_champs_profil(self, eglise, globale):
        self.globale = globale
        self.eglise_fixe = eglise
        roles = Profil.ROLES if globale else Profil.ROLES_CREABLES_PAR_ADMIN_EGLISE
        self.fields['profil_role'].choices = tuple(roles)
        if globale:
            self.fields['eglise'] = forms.ModelChoiceField(
                queryset=Eglise.objects.order_by('nom_eglise'), required=False,
                label='Église de rattachement', empty_label='— Sélectionner une église —',
                help_text="Obligatoire, sauf pour les profils globaux (Admin financier, Utilisateur).",
                widget=forms.Select(attrs={'id': 'profil-eglise'}),
            )
        self.fields['ministere'] = _champ_ministere(eglise, toutes=globale)

    def controler_profil(self, cleaned):
        role = cleaned.get('profil_role')
        eglise = self.eglise_fixe
        if self.globale:
            eglise = cleaned.get('eglise')
            if role in Profil.ROLES_GLOBAUX:
                cleaned['eglise'] = eglise = None
            elif eglise is None and 'eglise' not in self.errors:
                self.add_error('eglise', "Choisissez l'église de ce compte.")
        ministere = cleaned.get('ministere')
        if role == Profil.ROLE_UTILISATEUR_MINISTERE:
            if not ministere:
                self.add_error('ministere', "Choisissez le ministère de cet utilisateur.")
            elif self.globale and eglise is not None and not MinistereAuSeinEglise.objects.filter(
                eglise=eglise, ministere_departement=ministere,
            ).exists():
                self.add_error('ministere', "Ce ministère n'est pas enregistré dans l'église choisie.")
        return cleaned


class OperateurCreationForm(ProfilEgliseMixin, NomsEnMajusculesMixin, UserCreationForm):
    """Création d'un compte avec son profil. Admin église : tous profils sauf Admin_Financier
    et Utilisateur, dans son église. Gestionnaire global : tous les profils, dans l'église choisie."""

    profil_role = forms.ChoiceField(
        label='Profil',
        choices=(),
        initial=Profil.ROLE_OPERATEUR_EGLISE,
        widget=forms.Select(attrs={'id': 'profil-role'}),
    )

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ('username', 'last_name', 'first_name', 'email', 'password1', 'password2')

    class Media:
        js = ('AppInvite/password-generator.js',)

    def __init__(self, *args, eglise=None, globale=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.preparer_champs_profil(eglise, globale)
        self.fields['password1'].widget.attrs['class'] = 'password-generator-field'
        self.fields['password2'].widget.attrs['class'] = 'password-generator-field'

    def clean(self):
        return self.controler_profil(super().clean())


class OperateurUpdateForm(ProfilEgliseMixin, NomsEnMajusculesMixin, forms.ModelForm):
    profil_role = forms.ChoiceField(
        label='Profil',
        choices=(),
        widget=forms.Select(attrs={'id': 'profil-role'}),
    )
    password1 = forms.CharField(
        label="Nouveau mot de passe",
        required=False,
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password', 'class': 'password-generator-field'}),
    )
    password2 = forms.CharField(
        label="Confirmer le nouveau mot de passe",
        required=False,
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password', 'class': 'password-generator-field'}),
    )

    class Meta:
        model = get_user_model()
        fields = ('username','last_name', 'first_name',  'email', 'is_active')

    def __init__(self, *args, eglise=None, globale=False, **kwargs):
        instance = kwargs.get('instance')
        super().__init__(*args, **kwargs)
        self.preparer_champs_profil(eglise, globale)
        if instance and hasattr(instance, 'profil'):
            self.fields['profil_role'].initial = instance.profil.role
            self.fields['ministere'].initial = instance.profil.ministere_id
            if globale:
                self.fields['eglise'].initial = instance.profil.eglise_id

    def clean(self):
        cleaned_data = super().clean()
        password1 = cleaned_data.get('password1')
        password2 = cleaned_data.get('password2')
        if password1 or password2:
            if password1 != password2:
                self.add_error('password2', "Les mots de passe ne correspondent pas.")
        return self.controler_profil(cleaned_data)

    def save(self, commit=True):
        user = super().save(commit=False)
        profil = getattr(user, 'profil', None)
        if profil:
            profil.role = self.cleaned_data['profil_role']
            profil.ministere = (
                self.cleaned_data.get('ministere')
                if profil.role == Profil.ROLE_UTILISATEUR_MINISTERE else None
            )
            champs = ['role', 'ministere']
            if self.globale:
                profil.eglise = self.cleaned_data.get('eglise')
                champs.append('eglise')
            profil.save(update_fields=champs)
        password = self.cleaned_data.get('password1')
        if password:
            user.set_password(password)
            if profil and not user.is_superuser:
                profil.mot_de_passe_a_changer = True
                profil.save(update_fields=['mot_de_passe_a_changer'])
        if commit:
            user.save()
        return user


class MotDePasseObligatoireForm(PasswordChangeForm):
    """Changement imposé après une création ou une réinitialisation."""


class DroitsProfilForm(forms.Form):
    """Droits Lire / Créer / Modifier / Supprimer d'UN profil (rôle) sur chaque sous-menu.

    Les droits peuvent être globaux ou personnalisés pour une église. « Lire » fait apparaître
    le sous-menu dans leur menu ; cocher Créer, Modifier ou Supprimer coche « Lire » d'office."""

    LIBELLES = (('lire', 'Lire'), ('creer', 'Créer'), ('modifier', 'Modifier'), ('supprimer', 'Supprimer'))

    def __init__(self, *args, role, eglise=None, modifiable=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.role = role
        self.eglise = eglise
        self.groupes = []
        existantes_qs = AutorisationRole.objects.filter(role=role, eglise=eglise)
        if eglise and not existantes_qs.exists():
            existantes_qs = AutorisationRole.objects.filter(role=role, eglise__isnull=True)
        existantes = {a.sous_menu_id: a for a in existantes_qs}
        groupe = None
        sous_menus = SousMenu.objects.filter(actif=True).select_related('menu').order_by(
            'menu__ordre', 'menu_id', 'ordre', 'nom')
        for sm in sous_menus:
            if groupe is None or groupe['menu'].pk != sm.menu_id:
                groupe = {'menu': sm.menu, 'lignes': []}
                self.groupes.append(groupe)
            a = existantes.get(sm.pk)
            cases = []
            for action, libelle in self.LIBELLES:
                nom = f'sm{sm.pk}_{action}'
                self.fields[nom] = forms.BooleanField(
                    required=False, label=libelle,
                    initial=bool(a and getattr(a, f'peut_{action}')),
                    disabled=not modifiable,
                )
                cases.append(self[nom])
            groupe['lignes'].append({'sous_menu': sm, 'cases': cases})
        self._sous_menus = [ligne['sous_menu'] for g in self.groupes for ligne in g['lignes']]

    def clean(self):
        cleaned = super().clean()
        for sm in self._sous_menus:
            ecriture = any(cleaned.get(f'sm{sm.pk}_{a}') for a in ('creer', 'modifier', 'supprimer'))
            if ecriture:
                cleaned[f'sm{sm.pk}_lire'] = True
        return cleaned

    def save(self):
        """Enregistre la matrice ; retourne le nombre de sous-menus ayant au moins un droit."""
        total = 0
        for sm in self._sous_menus:
            valeurs = {f'peut_{a}': bool(self.cleaned_data.get(f'sm{sm.pk}_{a}')) for a, _ in self.LIBELLES}
            if self.eglise or any(valeurs.values()):
                AutorisationRole.objects.update_or_create(
                    role=self.role, sous_menu=sm, eglise=self.eglise, defaults=valeurs)
            else:
                AutorisationRole.objects.filter(
                    role=self.role, sous_menu=sm, eglise__isnull=True,
                ).delete()
            if any(valeurs.values()):
                total += 1
        return total


class DDMMYYYYDateInput(forms.DateInput):
    input_type = 'text'
    format = '%d/%m/%Y'

    def __init__(self, attrs=None, format=None):
        default_attrs = {
            'class': 'form-control date-picker-fr',
            'placeholder': 'JJ/MM/AAAA',
            'autocomplete': 'off',
            'inputmode': 'numeric',
            'pattern': '[0-3][0-9]/[0-1][0-9]/[0-9]{4}'
        }
        if attrs:
            default_attrs.update(attrs)
            if 'class' in attrs and 'date-picker-fr' not in attrs['class']:
                default_attrs['class'] = f"{attrs['class']} date-picker-fr".strip()
        super().__init__(attrs=default_attrs, format=format or self.format)


class DateFormatModelForm(NomsEnMajusculesMixin, forms.ModelForm):
    VALEUR_VIDE = 'Aucun'

    def _post_clean(self):
        super()._post_clean()
        self._remplir_vides_par_aucun()

    def _remplir_vides_par_aucun(self):
        """Tout champ texte (alphanumérique) laissé vide est enregistré avec
        « Aucun » au lieu de NULL / chaîne vide. Appliqué sur l'objet APRÈS les
        validations (un numéro de téléphone vide ne doit pas subir le
        validateur de format). Les champs trop courts (< 5 car.) et uniques
        sont laissés tels quels."""
        for nom, champ in self.fields.items():
            if champ is None or not isinstance(champ, forms.CharField) or type(champ).__name__ != 'CharField':
                continue
            try:
                mf = self.instance._meta.get_field(nom)
            except Exception:
                continue
            if not isinstance(mf, (models.CharField, models.TextField)) or mf.unique:
                continue
            if mf.max_length and mf.max_length < len(self.VALEUR_VIDE):
                continue
            if getattr(self.instance, nom, None) in (None, ''):
                setattr(self.instance, nom, self.VALEUR_VIDE)
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # L'église est imposée par le profil connecté, jamais par le navigateur.
        self.fields.pop('eglise', None)
        # Remove any fields that are None to avoid template iteration errors
        none_keys = [name for name, fld in list(self.fields.items()) if fld is None]
        for name in none_keys:
            del self.fields[name]
        for field in self.fields.values():
            if field is None:
                continue
            if isinstance(field, forms.DateField):
                field.input_formats = ['%d/%m/%Y', '%Y-%m-%d']
                widget = field.widget
                if isinstance(widget, forms.DateInput):
                    widget.format = '%d/%m/%Y'
                    widget.attrs.setdefault('placeholder', 'JJ/MM/AAAA')
                    widget.attrs.setdefault('autocomplete', 'off')
                    widget.attrs.setdefault('inputmode', 'numeric')
                    widget.attrs.setdefault('pattern', '[0-3][0-9]/[0-1][0-9]/[0-9]{4}')
                    # Un widget déclaré avec type='date' garde input_type='date' :
                    # le navigateur rejette alors la valeur JJ/MM/AAAA et vide le champ.
                    widget.input_type = 'text'
                    widget.attrs.pop('type', None)
                    classes = widget.attrs.get('class', '').split()
                    for classe_requise in ('form-control', 'date-picker-fr'):
                        if classe_requise not in classes:
                            classes.append(classe_requise)
                    widget.attrs['class'] = ' '.join(classes).strip()
                    field.widget = widget
                else:
                    field.widget = DDMMYYYYDateInput(attrs=getattr(widget, 'attrs', {}))
        self._ajuster_largeurs()

    # ------------------------------------------------------------------
    # LARGEUR DES ZONES DE SAISIE (formulaires à taille fixe, non responsive)
    # Chaque champ reçoit une largeur (en « ch » = largeur d'un caractère)
    # calculée d'après la longueur de sa propriété (max_length du modèle,
    # plus longue option d'une liste, etc.). Pour changer le réglage :
    # modifier les nombres dans `_largeur_ch` ci-dessous.
    # ------------------------------------------------------------------
    def _largeur_ch(self, field):
        widget = field.widget
        if isinstance(widget, (forms.CheckboxInput, forms.FileInput, forms.HiddenInput,
                               forms.Textarea, forms.RadioSelect, forms.CheckboxSelectMultiple)):
            return None
        if 'select2' in type(widget).__name__.lower():
            return None                      # listes à recherche : pleine largeur de la colonne
        if isinstance(widget, forms.DateInput):
            return 16                        # JJ/MM/AAAA
        if isinstance(field, forms.ModelChoiceField):
            return None                      # clé étrangère : pleine largeur de la colonne
        if isinstance(field, forms.ChoiceField) and isinstance(widget, forms.Select):
            try:
                plus_long = max(len(str(libelle)) for _, libelle in field.choices)
            except (TypeError, ValueError):
                return None
            return min(max(plus_long + 6, 14), 60)
        if isinstance(field, forms.IntegerField):
            return 12
        if isinstance(field, forms.DecimalField):
            return 20
        longueur = getattr(field, 'max_length', None)
        if longueur:
            return min(max(longueur + 3, 10), 60)
        return None

    def _ajuster_largeurs(self):
        for field in self.fields.values():
            if field is None:
                continue
            largeur = self._largeur_ch(field)
            if not largeur:
                continue
            style = field.widget.attrs.get('style', '')
            if 'width' in style:
                continue                     # une largeur explicite a priorité
            if style and not style.rstrip().endswith(';'):
                style += ';'
            field.widget.attrs['style'] = f"{style}width:{largeur}ch;max-width:100%;"


class ProgrammeAccueilForm(forms.Form):
    """En-tête de saisie des invités."""
    date_programme = forms.DateField(
        label="Date du programme", initial=timezone.localdate, input_formats=['%Y-%m-%d', '%d/%m/%Y'],
        widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'))
    nom_programme = forms.ChoiceField(
        label="Nom du programme", choices=[('', '— Choisir —')] + Invite.NOM_PROGRAMME)
    natureprogramme = forms.ChoiceField(
        label="Nature du programme", required=False,
        choices=[('', '— Choisir —')] + Invite.NATURE_PROGRAMME)


class InviteForm(DateFormatModelForm):
    # Listes "ouvertes" : recherche instantanée dans la liste existante
    # (via <datalist>, même principe que EgliseForm.ville) et possibilité de
    # saisir une valeur non répertoriée. Les champs modèle correspondants
    # (AppInvite/models.py) n'ont volontairement plus de `choices=`, afin que
    # `Invite.full_clean()` n'y bloque pas la sauvegarde d'une valeur inédite.
    CHAMPS_LISTE_OUVERTE = (
        'ville', 'commune_inv', 'group_ethni', 'communaute_origine',
    )

    natureprogramme = forms.ChoiceField(
        required=False, label="Nature du programme",
        choices=[],
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    nom_programme = forms.ChoiceField(
        required=False, label="Nom du programme",
        choices=[],
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    ville = forms.CharField(
        required=False, label="Ville d'habitation", max_length=50,
        widget=DatalistTextInput(attrs={'placeholder': "Sélectionner une ville existante ou en saisir une nouvelle..."}),
    )
    pays_origine = forms.CharField(
        required=False, initial="CÔTE D'IVOIRE", label="Pays d'origine",
    )
    commune_inv = forms.CharField(
        required=False, label="Commune d'habitation", max_length=50,
        widget=DatalistTextInput(attrs={'placeholder': "Sélectionner une commune existante ou en saisir une nouvelle..."}),
    )
    group_ethni = forms.CharField(
        required=False, label="Groupe Ethnique", max_length=50,
        widget=DatalistTextInput(attrs={'placeholder': "Sélectionner un groupe ethnique ou en saisir un nouveau..."}),
    )
    communaute_origine = forms.CharField(
        required=False, label="Communauté d'origine", max_length=50,
        widget=DatalistTextInput(attrs={'placeholder': "Sélectionner une communauté d'origine ou en saisir une nouvelle..."}),
    )

    # Listes fermées : catégories fixes qui ne doivent pas être modifiées à
    # la volée (elles sont utilisées ailleurs dans l'application - rapports,
    # filtres, etc.), mais qui bénéficient tout de même d'une recherche
    # instantanée grâce à Select2.
    sexe = forms.ChoiceField(
        choices=Invite._meta.get_field('sexe').choices, label="Sexe",
        widget=Select2Widget(attrs={'data-placeholder': "Sélectionner..."}),
    )
    categorie_inv = forms.ChoiceField(
        choices=Invite._meta.get_field('categorie_inv').choices, label="Catégorie",
        widget=Select2Widget(attrs={'data-placeholder': "Rechercher une catégorie..."}),
    )
    situation_matri = forms.ChoiceField(
        choices=Invite._meta.get_field('situation_matri').choices, label="Sit. Matrimoniale",
        widget=Select2Widget(attrs={'data-placeholder': "Rechercher une situation matrimoniale..."}),
    )
    group_sang = forms.ChoiceField(
        choices=Invite._meta.get_field('group_sang').choices, label="Groupe Sanguin",
        widget=Select2Widget(attrs={'data-placeholder': "Rechercher un groupe sanguin..."}),
    )

    invite_par = forms.CharField(required=False, label="Invité par")
    telephone_invite_par = forms.CharField(
        required=False,
        label="Téléphone de l'invitant",
        validators=[validate_optional_phone, validate_phone_max_digits],
        widget=forms.TextInput(attrs={'placeholder': 'Optionnel'}),
    )
    ouvrier_desuivi = forms.CharField(required=False)
    # Widget simple (sans le "Currently: ... Clear") : ce formulaire ne sert
    # qu'à la création, une valeur existante à afficher n'a jamais lieu
    # d'être. `accept="image/*"` filtre la sélection aux images côté
    # navigateur ; la capture par webcam/appareil photo est gérée en JS
    # dans invite_form_alluser.html, qui réinjecte ensuite l'image capturée
    # dans ce même champ avant l'envoi du formulaire.
    photo_inv = forms.ImageField(
        required=False,
        widget=forms.FileInput(attrs={'accept': 'image/*', 'id': 'id_photo_inv'}),
    )
    age_inv = forms.IntegerField(
        required=False,
        min_value=0,
        widget=forms.NumberInput(attrs={'min': '0', 'inputmode': 'numeric'}),
    )
    date_nais = forms.DateField(
        required=False,
        input_formats=['%d/%m/%Y'],
        widget=forms.DateInput(
            format='%d/%m/%Y',
            attrs={
                'class': 'form-control',
                'placeholder': 'JJ/MM/AAAA',
                'type': 'text'
            }
        )
    )
    # « Enregistré par » et « Modifié par » ne sont ni saisis ni affichés :
    # les vues les renseignent avec l'utilisateur connecté (utils.tracer_auteur).

    def _remplir_suggestions_datalist(self, nom_champ, choix_officiels):
        """Met à jour la liste de suggestions d'un champs texte avec les choix
        du modèle et la valeur actuellement enregistrée.
        """
        champ = self.fields.get(nom_champ)
        if champ is None or not isinstance(champ.widget, DatalistTextInput):
            return

        valeurs = []
        for valeur in choix_officiels:
            if isinstance(valeur, tuple):
                valeur = valeur[0]
            if valeur:
                valeurs.append(str(valeur).strip())

        if hasattr(self.instance, nom_champ) and getattr(self.instance, nom_champ):
            valeurs.append(str(getattr(self.instance, nom_champ)).strip())

        valeurs.extend(
            Invite.objects
            .exclude(**{f"{nom_champ}__isnull": True})
            .exclude(**{f"{nom_champ}__exact": ''})
            .values_list(nom_champ, flat=True)
            .distinct()
        )

        suggestions = []
        vus = set()
        for valeur in valeurs:
            if not valeur:
                continue
            cle = valeur.casefold()
            if cle in vus:
                continue
            vus.add(cle)
            suggestions.append(valeur)

        champ.widget.choices = sorted(suggestions, key=lambda v: v.casefold())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Les trois champs requis : nom, prénom et téléphone de l'invité.
        for champ in ('nom_inv', 'prenoms_inv', 'telephone_inv'):
            if champ in self.fields:
                self.fields[champ].required = True

        # Les champs liés à l'invitant restent facultatifs dans tous les
        # formulaires portant ce modèle, même si un autre code ou un autre
        # contexte venait à réutiliser ce form pour d'autres vues.
        for champ in ('invite_par', 'telephone_invite_par'):
            if champ in self.fields:
                self.fields[champ].required = False

        # Les autres champs restent visibles dans le formulaire, mais ne sont pas obligatoires.
        for nom_champ, field in self.fields.items():
            if nom_champ not in {'nom_inv', 'prenoms_inv', 'telephone_inv', 'invite_par', 'telephone_invite_par'}:
                field.required = False

        # Les champs programme doivent rester sélectionnables dans le formulaire
        # de modification, avec les valeurs officielles et les valeurs déjà
        # saisies dans l'application.
        choix_programme = [('', '---------')]
        for valeur, libelle in Invite.NOM_PROGRAMME:
            choix_programme.append((valeur, libelle))

        for valeur in Invite.objects.exclude(nom_programme__isnull=True).exclude(nom_programme='').values_list('nom_programme', flat=True).distinct():
            if not any(option[0] == valeur for option in choix_programme):
                choix_programme.append((valeur, valeur))

        self.fields['nom_programme'].choices = sorted(
            choix_programme[1:], key=lambda item: str(item[1]).casefold()
        )
        self.fields['nom_programme'].choices = [('', '---------')] + self.fields['nom_programme'].choices

        choix_nature = [('', '---------')]
        for valeur, libelle in Invite.NATURE_PROGRAMME:
            choix_nature.append((valeur, libelle))

        for valeur in Invite.objects.exclude(natureprogramme__isnull=True).exclude(natureprogramme='').values_list('natureprogramme', flat=True).distinct():
            if not any(option[0] == valeur for option in choix_nature):
                choix_nature.append((valeur, valeur))

        self.fields['natureprogramme'].choices = sorted(
            choix_nature[1:], key=lambda item: str(item[1]).casefold()
        )
        self.fields['natureprogramme'].choices = [('', '---------')] + self.fields['natureprogramme'].choices

        # Pour chacune des 4 listes "ouvertes", on propose comme suggestions
        # la liste officielle des choix ET les valeurs déjà saisies pour
        # d'anciens invités (au cas où quelqu'un ait déjà ajouté une valeur
        # absente de la liste officielle : elle réapparaît alors comme
        # suggestion pour les prochaines saisies). Les champs modèle n'ayant
        # plus de `choices=`, la liste officielle de chacun est reprise
        # explicitement ici depuis les constantes définies sur `Invite`.
        listes_officielles = {
            'ville': Invite.VILLES,
            'commune_inv': Invite.COMMUNES,
            'group_ethni': Invite.groupe_ethnique,
        }
        for nom_champ in self.CHAMPS_LISTE_OUVERTE:
            self._remplir_suggestions_datalist(
                nom_champ,
                listes_officielles.get(nom_champ, [])
            )

        for nom_champ, champ in self.fields.items():
            if (
                isinstance(champ, (forms.CharField, forms.ChoiceField))
                and champ.initial in (None, '', 'Aucun', 'aucun')
            ):
                champ.initial = ''

    def clean_invite_par(self):
        value = self.cleaned_data.get('invite_par')
        if value is None:
            return ''
        return value.strip()

    def clean_telephone_invite_par(self):
        value = self.cleaned_data.get('telephone_invite_par')
        if value in (None, '', 'Aucun', 'aucun'):
            return ''
        return value.strip()

    def clean(self):
        cleaned_data = super().clean()
        age = cleaned_data.get('age_inv')
        date_nais = cleaned_data.get('date_nais')
        aujourd_hui = date.today()

        if age is not None and not date_nais:
            try:
                cleaned_data['date_nais'] = aujourd_hui.replace(
                    year=aujourd_hui.year - age
                )
            except ValueError:
                # Le 29 février devient le 28 février pour les années non
                # bissextiles.
                cleaned_data['date_nais'] = aujourd_hui.replace(
                    year=aujourd_hui.year - age, day=28
                )
        elif date_nais and age is None:
            age_calcule = aujourd_hui.year - date_nais.year
            if (aujourd_hui.month, aujourd_hui.day) < (date_nais.month, date_nais.day):
                age_calcule -= 1
            cleaned_data['age_inv'] = max(age_calcule, 0)

        for nom_champ, champ in self.fields.items():
            if champ.required or nom_champ in {'photo_inv', 'date_nais', 'date_programme', 'age_inv', 'deja_baptise'}:
                continue
            if isinstance(champ, (forms.CharField, forms.ChoiceField)) and not cleaned_data.get(nom_champ):
                cleaned_data[nom_champ] = Invite.VALEUR_PAR_DEFAUT if nom_champ not in {'telephone_invite_par', 'invite_par'} else ''
        return cleaned_data

    class Meta:
        model = Invite
        fields = [
            'date_programme','nom_programme','natureprogramme','nom_inv', 'prenoms_inv','sexe','group_ethni','categorie_inv',
            'date_nais','age_inv','telephone_inv','nationalite','pays_origine','ville','commune_inv','quartier_inv','sous_quartier_inv',
            'num_appartement','point_repere','invite_par','telephone_invite_par',
            'communaute_origine','profession_inv', 'situation_matri', 'group_sang', 'photo_inv','motif_inv',
            'infos_complementaire', 'qualite', 'ouvrier_desuivi',
            'num_eglisedemaison', 'deja_baptise'
        ]
#********************************
class VisiteForm(DateFormatModelForm):
    date_visite = forms.DateField(
        input_formats=['%d/%m/%Y'],
        widget=forms.DateInput(
            format='%d/%m/%Y',
            attrs={
                'class': 'form-control',
                'placeholder': 'JJ/MM/AAAA',
                'type': 'text'
            }
        )
    )
    class Meta:
        model = Visite
        fields = [
            'date_visite', 'identite_visiteur','organisation', 'respo_visiteur', 'motif_inv',
             'membres_delegation', 'est_responsable_siege'
        ]
#*************************************************

class MembreForm(DateFormatModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Seuls le nom et les prénoms sont obligatoires : avec ces deux
        # informations on peut enregistrer un nouveau membre. Tous les autres
        # champs sont facultatifs.
        for nom_champ, champ in self.fields.items():
            champ.required = nom_champ in ('nom', 'prenoms')
        # Un téléphone vide est enregistré « Aucun » en base : la zone de saisie
        # doit rester vide, sinon la modification de la fiche est refusée.
        for nom_tel in ('Tel1', 'Tel2', 'whatsapp'):
            if str(self.initial.get(nom_tel) or '').strip().lower() == 'aucun':
                self.initial[nom_tel] = ''
        if 'Tel1' in self.fields:
            self.fields['Tel1'].label = 'Téléphone 1'
        if 'age' in self.fields:
            self.fields['age'].label = 'Âge'
            self.fields['age'].widget.attrs.update({'min': 0, 'max': 120})
            # 0 = âge inconnu (valeur par défaut en base) : champ affiché vide
            if not self.initial.get('age'):
                self.initial['age'] = None

        # La date de baptême d'un membre issu du parcours spirituel est celle du
        # jour de baptême enregistrée dans Baptise : elle ne se saisit pas ici.
        if self.instance.pk and 'date_bapt' in self.fields and self.instance.invite_source_id \
                and Baptise.objects.filter(pk=self.instance.invite_source_id).exists():
            self.fields['date_bapt'].disabled = True
            self.fields['date_bapt'].help_text = "Reprise du jour de baptême (modifiable depuis la page Baptême)."

        for field in self.fields.values():
            if field is None:
                continue
            widget = field.widget
            existing_classes = widget.attrs.get('class', '')
            if existing_classes:
                widget.attrs['class'] = f"{existing_classes} form-control"
            else:
                widget.attrs['class'] = 'form-control'
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs['class'] = 'form-check-input'

    def _clean_telephone(self, valeur, label):
        # Vide ou « Aucun » (tapé ou renvoyé par une page déjà ouverte) = pas de numéro
        if not valeur or valeur.strip().lower() == 'aucun':
            return ''
        chiffres = valeur.replace(' ', '')
        if not chiffres.isdigit() or len(chiffres) != 10:
            raise forms.ValidationError(
                f"{label} doit contenir 10 chiffres (format : 05 05 05 05 05)."
            )
        # Normalise l'affichage en "05 05 05 05 05"
        return ' '.join(chiffres[i:i + 2] for i in range(0, 10, 2))

    def clean_Tel1(self):
        return self._clean_telephone(self.cleaned_data.get('Tel1', ''), 'Le téléphone 1')

    def clean_Tel2(self):
        return self._clean_telephone(self.cleaned_data.get('Tel2', ''), 'Le téléphone 2')

    def clean_whatsapp(self):
        return self._clean_telephone(self.cleaned_data.get('whatsapp', ''), 'Le numéro WhatsApp')

    # Champs NOT NULL en base ayant une valeur par défaut : vide -> valeur par défaut
    def clean_age(self):
        valeur = self.cleaned_data.get('age')
        if valeur in (None, ''):
            return 0
        if not 0 <= valeur <= 120:
            raise forms.ValidationError("L'âge doit être compris entre 0 et 120 ans.")
        return valeur

    # Même principe que pour l'invité : l'âge et la date de naissance se
    # complètent mutuellement. La date, quand elle est saisie, fait foi.
    def clean(self):
        cleaned_data = super().clean()
        age = cleaned_data.get('age')
        date_nais = cleaned_data.get('date_nais')
        aujourd_hui = date.today()

        if date_nais:
            cleaned_data['age'] = aujourd_hui.year - date_nais.year - (
                (aujourd_hui.month, aujourd_hui.day) < (date_nais.month, date_nais.day)
            )
        elif age and 'date_nais' not in self.errors:
            try:
                cleaned_data['date_nais'] = aujourd_hui.replace(year=aujourd_hui.year - age)
            except ValueError:  # 29 février
                cleaned_data['date_nais'] = aujourd_hui.replace(year=aujourd_hui.year - age, day=28)
        return cleaned_data

    def clean_communaute_origine(self):
        return (self.cleaned_data.get('communaute_origine') or '').strip() or 'N/C'

    def clean_responsabilite(self):
        return (self.cleaned_data.get('responsabilite') or '').strip() or 'Ouvrier'

    def clean_date_nais(self):
        date_nais = self.cleaned_data.get('date_nais')
        if date_nais and date_nais > date.today():
            raise forms.ValidationError("La date de naissance ne peut pas être dans le futur.")
        return date_nais

    def clean_date_bapt(self):
        date_bapt = self.cleaned_data.get('date_bapt')
        if date_bapt and date_bapt > date.today():
            raise forms.ValidationError("La date de baptême ne peut pas être dans le futur.")
        return date_bapt

    class Meta:
        model = Membre
        fields = [
            'nom', 'prenoms', 'sexe', 'date_nais','age','lieu_naiss','groupe_sang','group_ethni', 'profession','Tel1','Tel2', 'situation_matrimoniale','eglise_locale','communaute_origine',
            'date_entree_ministere','ministere_abrege','nbre_enfants', 'baptise', 'email', 'code_cellule','whatsapp', 'commune','responsabilite','date_bapt', 'eglise_bapt',
            'eglise_origine','quartier', 'num_porte', 'travailleur', 'eglise', 'eglise_maison', 'date_statut', 'historique', 'autre_infos', 'statut','personne_a_contacter','region_mission','zone',
            'image_cni', 'photo_membre'
        ]
        widgets = {
            'commune': Select2Widget(attrs={'data-placeholder': 'Rechercher une commune...'}),
            'eglise': Select2Widget(attrs={'data-placeholder': "Rechercher une église..."}),
            'eglise_maison': Select2Widget(attrs={'data-placeholder': "Rechercher une église de maison..."}),
            'historique': forms.Textarea(attrs={'rows': 3}),
            'autre_infos': forms.Textarea(attrs={'rows': 3}),
        }
"""
class PasteurForm(DateFormatModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if field is None:
                continue
            field.required = True
        
    # Les champs entiers NOT NULL (défaut 0) laissés vides -> 0 au lieu de None
    def _entier_ou_zero(self, nom):
        valeur = self.cleaned_data.get(nom)
        return 0 if valeur in (None, '') else valeur

    def clean_nb_enfants(self):
        return self._entier_ou_zero('nb_enfants')

    def clean_anciennete(self):
        return self._entier_ou_zero('anciennete')

    def clean_agepst(self):
        return self._entier_ou_zero('agepst')

    class Meta:
        model = Pasteur
        fields = [
            'mle_pst', 'titre','fonction', 'nom_pst', 'prenoms_pst', 'sexe', 'cel1', 'cel2',
            'situationmatri', 'nom_prenoms_epouse', 'nb_enfants', 'date_nais', 'date_bapt',
            'date_prise_fonction', 'statut', 'date_mariage', 'promotion','anciennete', 'autre_responsabilite',
            'contact_epouse', 'est_etabli', 'email','pays_origine', 'agepst', 'prem_chp_mis',
            'champ_mission', 'photo_pst','photo_epouse','autres_info'
        ]
        widgets = {
            'champ_mission': Select2Widget(attrs={'data-placeholder': "Rechercher un champ de mission..."}),
        }
        """
class PasteurForm(DateFormatModelForm):
    # Champs exigés dans ce formulaire (les autres suivent le modèle)
    CHAMPS_OBLIGATOIRES = [
        'mle_pst','nom_pst', 'prenoms_pst',
    ]

    # Entiers NOT NULL (défaut 0) : vide -> 0
    CHAMPS_ENTIERS = ['nb_enfants', 'agepst']

    # Ancienneté : affichage seul (« 5 ans et 3 mois »), jamais saisi.
    anciennete_txt = forms.CharField(
        required=False, disabled=True, label="Ancienneté",
        widget=forms.TextInput(attrs={
            'readonly': True, 'tabindex': '-1', 'class': 'form-control',
            'style': 'width:100%;max-width:100%;',
        }),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for nom in self.CHAMPS_OBLIGATOIRES:
            self.fields[nom].required = True

        for nom in self.CHAMPS_ENTIERS:
            self.fields[nom].required = False

        # « Est établi » : jamais saisi à la main. Il s'active tout seul dès que le
        # pasteur est rattaché à une église (affectation en cours, pasteur actuel ou
        # second d'une église) et se désactive sinon. Champ `disabled` : Django ignore
        # alors ce que le navigateur envoie et garde la valeur calculée ci-dessous.
        est_etabli = self.fields['est_etabli']
        est_etabli.required = False
        est_etabli.disabled = True
        pasteur_existant = kwargs.get('instance')
        self.initial['est_etabli'] = bool(
            pasteur_existant is not None and pasteur_existant.pk
            and pasteur_existant.rattache_a_une_eglise
        )

        # L'ancienneté n'est jamais saisie : elle est calculée à partir de la
        # date de prise de fonction (affichage en direct par form-age.js,
        # valeur définitive recalculée ici côté serveur).
        instance = kwargs.get('instance')
        self.fields['anciennete_txt'].initial = anciennete_texte(
            getattr(instance, 'date_prise_fonction', None)
        )

    def _entier_ou_zero(self, nom):
        valeur = self.cleaned_data.get(nom)
        return 0 if valeur in (None, '') else valeur

    def clean_nb_enfants(self):
        return self._entier_ou_zero('nb_enfants')

    def clean_date_prise_fonction(self):
        valeur = self.cleaned_data.get('date_prise_fonction')
        if valeur and valeur > date.today():
            raise forms.ValidationError("La date de prise de fonction ne peut pas être dans le futur.")
        return valeur

    def save(self, commit=True):
        # Colonne `anciennete` (texte « 2 ans 9 mois ») recalculée à chaque
        # enregistrement depuis la date de prise de fonction.
        pasteur = super().save(commit=False)
        pasteur.anciennete = anciennete_texte(self.cleaned_data.get('date_prise_fonction'))
        if commit:
            pasteur.save()
            self.save_m2m()
        return pasteur

    def clean_agepst(self):
        return self._entier_ou_zero('agepst')

    class Meta:
        model = Pasteur
        fields = [
            'mle_pst', 'titre', 'fonction', 'nom_pst', 'prenoms_pst', 'sexe',
            'cel1', 'cel2', 'situationmatri', 'nom_prenoms_epouse', 'nb_enfants',
            'date_nais', 'date_bapt', 'date_prise_fonction', 'statut',
            'date_mariage', 'promotion', 'autre_responsabilite',
            'contact_epouse', 'est_etabli', 'email', 'pays_origine', 'agepst',
            'prem_chp_mis', 'champ_mission', 'photo_pst', 'photo_epouse',
            'autres_info',
        ]
        widgets = {
            'champ_mission': Select2Widget(
                attrs={'data-placeholder': "Rechercher un champ de mission..."}
            ),
            # Champ fichier simple (sans « Actuellement : chemin… Effacer… ») :
            # la photo actuelle est déjà visible dans l'aperçu du formulaire.
            'photo_pst': forms.FileInput(attrs={'accept': 'image/*'}),
            'photo_epouse': forms.FileInput(attrs={'accept': 'image/*'}),
        }

class EgliseForm(DateFormatModelForm):
    ville = forms.CharField(
        label="Ville/Commune",
        max_length=50,
        widget=DatalistTextInput(attrs={'placeholder': "Sélectionner une ville existante ou en saisir une nouvelle..."}),
        help_text="Choisissez une ville dans la liste ou tapez le nom d'une nouvelle ville si elle n'y figure pas.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Région : obligatoire (sauf si une zone est choisie, auquel cas la
        # région de la zone est reprise automatiquement dans clean()).
        # Zone : FACULTATIVE, ne bloque jamais l'enregistrement.
        self.fields['NomRegion'].required = False
        self.fields['NomRegion'].queryset = RegionChampsMission.objects.select_related(
            'nom_station__nomchampsmission__typedechamp'
        ).order_by('nom_region')
        self.fields['NomRegion'].label_from_instance = lambda r: (
            f"{r.nom_region} — {r.nom_station.nom_station} / "
            f"{r.nom_station.nomchampsmission.nomduchamp}"
        )
        self.fields['NomZone'].required = False
        # Zones filtrées par la région sélectionnée : l'utilisateur ne voit que
        # les zones de la région choisie (mise à jour dynamique côté navigateur
        # via ajax_zones_par_region, contrôle équivalent côté serveur ici).
        zones = ZoneChampsMission.objects.select_related(
            'nom_region'
        ).order_by('nom_region__nom_region', 'nom_zone')
        region_id = None
        if self.is_bound:
            region_id = self.data.get(self.add_prefix('NomRegion')) or None
        elif self.instance and self.instance.pk:
            region_id = self.instance.NomRegion_id
        if region_id:
            try:
                zones = zones.filter(nom_region_id=int(region_id))
            except (TypeError, ValueError):
                zones = zones.none()
        elif not self.is_bound:
            # Création : aucune zone tant qu'une région n'est pas choisie.
            zones = zones.none()
        self.fields['NomZone'].queryset = zones
        self.fields['NomZone'].label_from_instance = lambda z: (
            f"{z.nom_zone} ({z.nom_region.nom_region})"
        )

        villes_officielles = [code for code, _ in Invite.VILLES]
        villes_utilisees = (
            Eglise.objects.exclude(ville__isnull=True)
            .exclude(ville__exact='')
            .values_list('ville', flat=True)
            .distinct()
        )
        toutes_les_villes = sorted(set(villes_officielles) | set(villes_utilisees))
        self.fields['ville'].widget.choices = toutes_les_villes

        for field in self.fields.values():
            if field is None:
                continue
            widget = field.widget
            existing_classes = widget.attrs.get('class', '')
            if existing_classes:
                widget.attrs['class'] = f"{existing_classes} form-control"
            else:
                widget.attrs['class'] = 'form-control'
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs['class'] = 'form-check-input'

    class Meta:
        model = Eglise
        fields = [
            'nom_eglise', 'typeEglise', 'NomRegion', 'NomZone', 'ville', 'quartier', 'sous_quartier', 'repere',
            'construite', 'contact', 'pasteur_actuel', 'pasteur_second', 'cel_eglise',
            'date_ouverture'
        ]
        widgets = {
            'pasteur_actuel': Select2Widget(attrs={'data-placeholder': "Rechercher un pasteur..."}),
            'pasteur_second': Select2Widget(attrs={'data-placeholder': "Rechercher un pasteur..."}),
            'NomRegion': Select2Widget(attrs={'data-placeholder': "Rechercher une région..."}),
            'NomZone': Select2Widget(attrs={'data-placeholder': "Zone (facultative)..."}),
        }

    def clean(self):
        cleaned = super().clean()
        region = cleaned.get('NomRegion')
        zone = cleaned.get('NomZone')
        if zone is not None:
            if region is None:
                # Zone seule : la région est celle de la zone.
                cleaned['NomRegion'] = zone.nom_region
                self.instance.NomRegion = zone.nom_region
            elif zone.nom_region_id != region.pk:
                self.add_error('NomZone', "Cette zone n'appartient pas à la région choisie.")
        elif region is None and 'NomRegion' not in self.errors:
            self.add_error('NomRegion', "Choisissez la région de l'église (la zone est facultative).")
        return cleaned


class EgliseMaisonForm(DateFormatModelForm):
    code_cellule = forms.CharField(
        label="Code cellule",
        max_length=8,
        validators=[code_cellule_validator],
        widget=forms.TextInput(attrs={
            'maxlength': '8',
            'pattern': '[A-Za-z0-9]{1,8}',
            'placeholder': 'Ex. CEL0001',
            'style': 'text-transform:uppercase;',
            'title': "1 à 8 caractères alphanumériques (lettres et/ou chiffres)",
        }),
        help_text="Code alphanumérique de 8 caractères maximum, sans espace (ex. CEL0001).",
    )

    class Meta:
        model = EgliseMaison
        fields = [
            'code_cellule', 'nom_respo', 'localite', 'contact_respo', 'eglise',
            'genre', 'effectif', 'categorie'
        ]

    def clean_code_cellule(self):
        """Normalise le code en majuscules pour garder un format homogène
        (ex. « cel001 » saisi devient « CEL001 »)."""
        valeur = self.cleaned_data.get('code_cellule', '')
        return valeur.upper().strip()


class DecesForm(DateFormatModelForm):
    class Meta:
        model = Deces
        fields = [
            'date_deces', 'nom_prenoms', 'sexe', 'ministere', 'age_dec',
        ]


class DisciplineForm(DateFormatModelForm):
    class Meta:
        model = Discipline
        fields = [
            'nature', 'date_disc', 'nom_prenoms', 'dept', 'motif',
            'age_dec', 'sexe', 'type', 'observation'
        ]

class EnfantAdoptifForm(DateFormatModelForm):
    pasteur = forms.ModelChoiceField(
        queryset=Pasteur.objects.order_by('nom_pst', 'prenoms_pst'),
        required=True, label="Pasteur (père)",
        # <select> ordinaire + recherche par le script global de base.html
        # (voir _widget_pasteur_pere plus bas : même réglage pour les 3 types d'enfants).
        widget=forms.Select(attrs={
            'class': 'champ-pasteur-pere',
            'data-placeholder': 'Rechercher un pasteur...',
        }),
        error_messages={'required': "Rattachez l'enfant à son pasteur (père)."},
    )

    class Meta:
        model = EnfantAdoptif
        fields = [
            'nom_prenoms', 'sexe', 'date_nais', 'age',
            'profession', 'vit_avec_famille', 'pasteur'
        ]

class MinistereDepartementForm(DateFormatModelForm):
    class Meta:
        model = MinistereDepartement
        widgets = {
            'pasteur': Select2Widget(attrs={'data-placeholder': 'Rechercher un pasteur...'}),
        }
        fields = [
            'designation_long', 'ministere_abrege', 'pasteur'
        ]


class MinistereAuSeinEgliseForm(DateFormatModelForm):
    class Meta:
        model = MinistereAuSeinEglise
        widgets = {
            'eglise': Select2Widget(attrs={'data-placeholder': 'Rechercher une église...'}),
            'ministere_departement': Select2Widget(attrs={'data-placeholder': 'Rechercher un ministère...'}),
            'pasteur_tete': Select2Widget(attrs={'data-placeholder': 'Rechercher le pasteur qui dirige...'}),
        }
        fields = [
            'eglise','ministere_departement', 'pasteur_tete', 'respo_region', 'contact_regional', 'respo_zone', 'contact_zonal',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['pasteur_tete'].help_text = (
            "Repris automatiquement du pasteur responsable du ministère / département choisi "
            "(inutile de le saisir deux fois) ; modifiable si besoin.")

    def clean(self):
        """Évite la double saisie : sans pasteur indiqué, on prend celui qui est
        déjà responsable du ministère / département (MinistereDepartement.pasteur)."""
        donnees = super().clean()
        ministere = donnees.get('ministere_departement')
        if ministere and not donnees.get('pasteur_tete') and ministere.pasteur_id:
            donnees['pasteur_tete'] = ministere.pasteur
        return donnees

# ------------------------------------ Affectation ---------------------#

class AffectationForm(DateFormatModelForm):
    class Meta:
        model = Affectation
        widgets = {
            'anneedebut': forms.DateInput(format='%d/%m/%Y', attrs={'type': 'text'}),
            'anneefin': forms.DateInput(format='%d/%m/%Y', attrs={'type': 'text'}),
            'pasteur': Select2Widget(attrs={'data-placeholder': 'Rechercher un pasteur...'}),
            'eglise': Select2Widget(attrs={'data-placeholder': 'Rechercher une église...'}),
            'ministere': Select2Widget(attrs={'data-placeholder': 'Rechercher un ministère...'}),
            'ChampsMission': Select2Widget(attrs={'data-placeholder': 'Rechercher un champ de mission...'}),
        }
        fields = ['pasteur', 'fonction', 'eglise', 'ministere', 'ChampsMission', 'anneedebut', 'anneefin', 'duree']

    def __init__(self, *args, choisir_eglise=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fin_deja_saisie = False

        # Administrateur Django (superutilisateur) : il n'a pas d'église
        # propre, il choisit donc l'église dans une liste de sélection.
        # Pour les autres comptes, le champ reste retiré (cf. classe de base)
        # et l'église est imposée par la vue d'après le profil connecté.
        if choisir_eglise:
            self.fields['eglise'] = forms.ModelChoiceField(
                queryset=Eglise.objects.order_by('nom_eglise'),
                required=True,
                label='Église',
                widget=Select2Widget(attrs={'data-placeholder': 'Rechercher une église...'}),
            )
            if self.instance and self.instance.pk:
                self.fields['eglise'].initial = self.instance.eglise_id
            # Remet les champs dans l'ordre déclaré dans Meta.fields
            self.order_fields(list(self.Meta.fields))

        if self.instance and self.instance.pk:
            try:
                original = Affectation.objects.get(pk=self.instance.pk)
            except Affectation.DoesNotExist:
                original = None

            if original and original.anneefin:
                self.fin_deja_saisie = True
                for nom_champ in self.fields:
                    self.fields[nom_champ].disabled = True

    def clean(self):
        cleaned_data = super().clean()

        # --- Blocage modification affectation clôturée ---
        if self.fin_deja_saisie and self.instance and self.instance.pk:
            original = Affectation.objects.get(pk=self.instance.pk)
            for nom_champ in self.fields:
                if hasattr(original, nom_champ):
                    cleaned_data[nom_champ] = getattr(original, nom_champ)
            raise forms.ValidationError(
                "Cette affectation est clôturée (date de fin déjà renseignée) "
                "et ne peut plus être modifiée."
            )
        # --- Vérification date de fin > date de début ---
        anneedebut = cleaned_data.get('anneedebut')
        anneefin = cleaned_data.get('anneefin')

        if anneedebut and anneefin:
            if anneefin <= anneedebut:
                raise forms.ValidationError(
                    "La date de fin doit être strictement supérieure à la date de début."
                )
            

        # --- Blocage affectation en cours pour ce pasteur ---
        pasteur = cleaned_data.get('pasteur')
        anneedebut = cleaned_data.get('anneedebut')

        if pasteur and anneedebut:
            # Cherche une affectation active pour ce pasteur :
            # - sans date de fin (en cours indéfinie)
            # - ou avec une date de fin dans le futur
            affectation_active = Affectation.objects.filter(
                pasteur=pasteur,
            ).filter(
                # Pas de date de fin (mission toujours en cours)
                Q(anneefin__isnull=True) |
                # Ou date de fin dans le futur
                Q(anneefin__gte=date.today())
            )

            # En modification, on exclut l'instance courante pour ne pas
            # bloquer l'édition de sa propre affectation active
            if self.instance and self.instance.pk:
                affectation_active = affectation_active.exclude(pk=self.instance.pk)

            if affectation_active.exists():
                affectation = affectation_active.first()
                if affectation.anneedebut:
                    depuis = f"depuis le {affectation.anneedebut.strftime('%d/%m/%Y')}"
                else:
                    # Affectation créée automatiquement avec l'église (dates à compléter).
                    depuis = "(dates à compléter)"
                raise forms.ValidationError(
                    f"Ce pasteur {affectation.pasteur.nom_complet} a déjà une affectation en cours "
                    f"{depuis}. "
                    f"Veuillez la compléter/clôturer avant d'en créer une nouvelle."
                )

        return cleaned_data
    #--- fin form affectation------------------#

class ChronoPastoralForm(DateFormatModelForm):
    class Meta:
        model = ChronoPastoral
        fields = [
            'eglise', 'pasteur', 'nom_complet', 'date_arriv', 'date_depart',
            'motifs', 'observation'
        ]


class ParcoursMissionnaireForm(DateFormatModelForm):
    class Meta:
        model = ParcoursMissionnaire
        fields = [
            'pasteur','eglise_ministere', 'responsabilite', 'date_debut', 'fin_parcours',
            'duree'
        ]


class ResponsableDuChampForm(DateFormatModelForm):
    class Meta:
        model = ResponsableDuChamp
        fields = [
            'designation', 'nom_pasteur', 'contact_pst1', 'contact_pst2', 'email',
            'bp', 'zone_el', 'respo_zone', 'contact_zonal', 'email_zonal',
            'bp_zone', 'region_miss', 'respo_region', 'contact_regional',
            'email_region', 'bp_region'
        ]


class NaissanceForm(DateFormatModelForm):
    class Meta:
        model = Naissance
        fields = [
            'date_nais', 'date_presentation', 'sexe', 'nom_complet_enf', 'nom_complet_pr',
            'nom_complet_mr',
        ]

    def clean(self):
        donnees = super().clean()
        naissance, presentation = donnees.get('date_nais'), donnees.get('date_presentation')
        if naissance and presentation and presentation < naissance:
            self.add_error('date_presentation',
                           "La date de présentation ne peut pas être antérieure à la date de naissance.")
        return donnees


class MariageForm(DateFormatModelForm):
    class Meta:
        model = Mariage
        fields = [
            'nom_complet_fr', 'eglise_fr', 'nom_complet_sr', 'eglise_sr',
            'date_mariage', 'lieu_mar', 'beni_par', 'observation',
        ]


def _widget_pasteur_pere():
    """Liste « Pasteur (père) » des formulaires enfant : un <select> ordinaire que le
    script global de base.html transforme en liste avec recherche. (Avec Select2Widget
    de django-select2, aucun script n'était chargé dans ces pages : la liste restait
    un champ brut, grisé, qui n'affichait pas clairement le nom du père.)
    La classe `champ-pasteur-pere` fixe la couleur du texte (presentation.css)."""
    return forms.Select(attrs={
        'class': 'champ-pasteur-pere',
        'data-placeholder': 'Rechercher un pasteur...',
    })


def _champ_pasteur_pere():
    """Sélecteur du pasteur (père) auquel l'enfant (fils) est rattaché."""
    return forms.ModelChoiceField(
        queryset=Pasteur.objects.order_by('nom_pst', 'prenoms_pst'),
        required=True, label="Pasteur (père)",
        widget=_widget_pasteur_pere(),
        error_messages={'required': "Rattachez l'enfant à son pasteur (père)."},
    )


class EnfantProtegeForm(DateFormatModelForm):
    pasteur = _champ_pasteur_pere()

    class Meta:
        model = EnfantProtege
        fields = [
            'nom_prenoms_enfadop', 'sexe', 'date_nais', 'age_enftleg',
            'profession_enf', 'vit_aveclafamille', 'pasteur'
        ]


class EnfantLegitimeForm(DateFormatModelForm):
    pasteur = _champ_pasteur_pere()

    class Meta:
        model = EnfantLegitime
        fields = [
            'nom_prenoms_enfleg', 'sexe', 'date_nais', 'age_enftleg',
            'profession_enf', 'vit_aveclafamille', 'pasteur'
        ]


class PasteurMultipleChoiceField(forms.ModelMultipleChoiceField):
    """Affiche, pour chaque pasteur du multi-select, son nom complet ET son
    numéro de téléphone (contact 1), comme demandé."""
    def label_from_instance(self, obj):
        numero = obj.cel1 or "Numéro non renseigné"
        return f"{obj.nom_complet} — {numero}"


class EgliseMultipleChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.nom_eglise} — {obj.ville} / {obj.quartier}"


class ChampsMissionForm(DateFormatModelForm):
    """Gestion d'un champ de mission et de ses pasteurs affectés."""
    pasteurs = PasteurMultipleChoiceField(
        queryset=Pasteur.objects.order_by('nom_pst', 'prenoms_pst'),
        required=False,
        label="Pasteurs affectés à ce champ",
        widget=Select2MultipleWidget(attrs={'data-placeholder': "Rechercher un ou plusieurs pasteurs..."}),
        help_text="Les pasteurs sélectionnés seront rattachés à ce champ de mission ; ceux qui "
                   "étaient précédemment rattachés et qui ne sont plus sélectionnés en seront détachés.",
    )
    class Meta:
        model = ChampsMission
        fields = [
            'typedechamp', 'nomduchamp', 'ResponsableChamp',
            'ContactResponsableChamps',
        ]
        widgets = {
            'typedechamp': Select2Widget(
                attrs={'data-placeholder': "Sélectionner un type de champ..."}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields['pasteurs'].initial = self.instance.pasteurs.all()

    def save(self, commit=True):
        champ = super().save(commit=commit)

        def _appliquer_pasteurs():
            pasteurs_selectionnes = set(self.cleaned_data.get('pasteurs') or [])
            pasteurs_actuels = set(champ.pasteurs.all())
            for pasteur in pasteurs_actuels - pasteurs_selectionnes:
                pasteur.champ_mission = None
                pasteur.save(update_fields=['champ_mission'])
            for pasteur in pasteurs_selectionnes - pasteurs_actuels:
                pasteur.champ_mission = champ
                pasteur.save(update_fields=['champ_mission'])

        if commit:
            _appliquer_pasteurs()
        else:
            self.save_m2m = _appliquer_pasteurs
        return champ


class TypeChampsMissionForm(DateFormatModelForm):
    class Meta:
        model = TypeChampsMission
        fields = [
            'lib_type_champ', 'ResponsableTypeChamp',
            'ContactResponsableTypeChamps',
        ]


class StationChampsMissionForm(DateFormatModelForm):
    class Meta:
        model = StationChampsMission
        fields = [
            'nomchampsmission', 'nom_station', 'ResponsableStation',
            'ContactResponsableStation',
        ]


class RegionChampsMissionForm(DateFormatModelForm):
    eglises = EgliseMultipleChoiceField(
        queryset=Eglise.objects.order_by('nom_eglise'),
        required=False,
        label="Églises rattachées à cette région",
        widget=Select2MultipleWidget(attrs={
            'data-placeholder': "Sélectionner les églises de cette région...",
        }),
        help_text="Une église ne peut être rattachée qu'à une seule région. "
                  "Elle sera déplacée si elle dépend déjà d'une autre région ; "
                  "les églises retirées sont détachées.",
    )

    class Meta:
        model = RegionChampsMission
        fields = [
            'nom_station', 'nom_region', 'ResponsableRegion',
            'ContactResponsableRegion',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields['eglises'].initial = self.instance.eglises_regionchampsmission.all()

    def save(self, commit=True):
        region = super().save(commit=commit)

        def appliquer_eglises():
            selectionnees = set(self.cleaned_data.get('eglises') or [])
            actuelles = set(region.eglises_regionchampsmission.all())
            for eglise in actuelles - selectionnees:
                eglise.NomRegion = None
                eglise.NomZone = None
                eglise.save(update_fields=['NomRegion', 'NomZone'])
            for eglise in selectionnees - actuelles:
                eglise.NomRegion = region
                # Une zone d'une autre région n'est plus valable.
                if eglise.NomZone_id and eglise.NomZone.nom_region_id != region.pk:
                    eglise.NomZone = None
                eglise.save(update_fields=['NomRegion', 'NomZone'])

        if commit:
            appliquer_eglises()
        else:
            self.save_m2m = appliquer_eglises
        return region


class EgliseZoneMultipleChoiceField(EgliseMultipleChoiceField):
    """Comme la liste des églises d'une région, avec en plus un rappel de la zone
    (ou à défaut de la région) à laquelle l'église est DÉJÀ rattachée : on voit ainsi
    ce que l'on déplace en la sélectionnant."""
    def label_from_instance(self, obj):
        libelle = super().label_from_instance(obj)
        if obj.NomZone_id:
            return f"{libelle}  [zone actuelle : {obj.NomZone.nom_zone}]"
        if obj.NomRegion_id:
            return f"{libelle}  [région : {obj.NomRegion.nom_region}]"
        return libelle


class ZoneChampsMissionForm(DateFormatModelForm):
    eglises = EgliseZoneMultipleChoiceField(
        queryset=Eglise.objects.select_related('NomZone', 'NomRegion').order_by('nom_eglise'),
        required=False,
        label="Églises rattachées à cette zone",
        widget=Select2MultipleWidget(attrs={
            'data-placeholder': "Rechercher une église (nom, ville, quartier) puis la sélectionner...",
        }),
        help_text="Tapez dans la zone pour rechercher une église précise, ou sélectionnez-en "
                  "plusieurs à la suite. Une église ne peut dépendre que d'une seule zone : elle "
                  "sera déplacée si elle est déjà dans une autre zone (et passera dans la région "
                  "de cette zone) ; les églises retirées de la liste sont détachées de la zone "
                  "mais restent dans leur région.",
    )

    class Meta:
        model = ZoneChampsMission
        fields = [
            'nom_region', 'nom_zone', 'ResponsableZone',
            'ContactResponsableZone',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields['eglises'].initial = self.instance.eglises_zonechampsmission.all()

    def save(self, commit=True):
        zone = super().save(commit=commit)

        def appliquer_eglises():
            selectionnees = list(self.cleaned_data.get('eglises') or [])
            ids = [e.pk for e in selectionnees]
            with transaction.atomic():
                # Églises retirées de la liste : détachées de la zone (elles gardent leur région).
                Eglise.objects.filter(NomZone=zone).exclude(pk__in=ids).update(NomZone=None)
                # Églises sélectionnées : rattachées à la zone ET à la région de la zone
                # (cohérence exigée par Eglise.clean ; suit aussi un changement de région de la zone).
                Eglise.objects.filter(pk__in=ids).update(
                    NomZone=zone, NomRegion_id=zone.nom_region_id)

        if commit:
            appliquer_eglises()
        else:
            self.save_m2m = appliquer_eglises
        return zone

# =====================================================================
#  PARCOURS SPIRITUEL : Cours de baptême / Baptisé / Discipolat
#  Ces formulaires reprennent les champs d'identité hérités de Invite
#  (héritage multi-tables) + les champs propres à l'étape.
# =====================================================================

CHAMPS_IDENTITE_INVITE = [
    'nom_inv', 'prenoms_inv', 'sexe', 'date_nais', 'age_inv', 'telephone_inv',
    'categorie_inv', 'situation_matri', 'profession_inv', 'ville',
    'commune_inv', 'quartier_inv',
]


class CoursBaptemeForm(DateFormatModelForm):
    class Meta:
        model = CoursBapteme
        # L'invité est identifié via la recherche par ID (champ caché
        # invite_source_id) : le champ 'invite' ne doit pas être exigé ici.
        fields = CHAMPS_IDENTITE_INVITE + [
            'date_inscription', 'session', 'formateur', 'statut', 'observation',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if field is None:
                continue
            existing = field.widget.attrs.get('class', '')
            if isinstance(field.widget, (forms.Select, forms.SelectMultiple)):
                field.widget.attrs['class'] = f"{existing} form-select".strip()
            elif not isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs['class'] = f"{existing} form-control".strip()


class _SessionParcoursForm(DateFormatModelForm):
    """Le « père » : en-tête d'un cours de baptême / de discipolat."""
    CHAMPS = ['libelle', 'date_debut', 'date_fin', 'pasteur_departement', 'responsable_cours', 'statut']

    def __init__(self, *args, **kwargs):
        kwargs.pop('eglise', None)
        super().__init__(*args, **kwargs)
        for nom in self.CHAMPS:
            self.fields[nom].required = True
        for field in self.fields.values():
            existing = field.widget.attrs.get('class', '')
            if isinstance(field.widget, forms.Select):
                field.widget.attrs['class'] = f"{existing} form-select".strip()
            else:
                field.widget.attrs['class'] = f"{existing} form-control".strip()

    def clean(self):
        data = super().clean()
        debut, fin = data.get('date_debut'), data.get('date_fin')
        if debut and fin and fin < debut:
            self.add_error('date_fin', "La date de fin doit être postérieure ou égale à la date de début.")
        return data


class SessionCoursBaptemeForm(_SessionParcoursForm):
    class Meta:
        model = SessionCoursBapteme
        fields = _SessionParcoursForm.CHAMPS


class SessionDiscipolatForm(_SessionParcoursForm):
    """En-tête du cours de discipolat. La promotion n'est plus saisie ici : elle vient du baptême."""

    class Meta:
        model = SessionDiscipolat
        fields = _SessionParcoursForm.CHAMPS


class SessionBaptemeForm(_SessionParcoursForm):
    """Le « père » du baptême : en-tête de la cérémonie (les baptisés en sont les lignes)."""

    class Meta:
        model = SessionBapteme
        fields = _SessionParcoursForm.CHAMPS + ['lieu_bapteme', 'officiant', 'promotion']


class DiscipolatForm(DateFormatModelForm):
    class Meta:
        model = Discipolat
        fields = CHAMPS_IDENTITE_INVITE + [
            'date_inscription', 'niveau', 'formateur', 'statut',
        ]

    def __init__(self, *args, **kwargs):
        kwargs.pop('eglise', None)
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if field is None:
                continue
            existing = field.widget.attrs.get('class', '')
            if isinstance(field.widget, (forms.Select, forms.SelectMultiple)):
                field.widget.attrs['class'] = f"{existing} form-select".strip()
            elif not isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs['class'] = f"{existing} form-control".strip()


# =====================================================================
#  MODULE FINANCE
# =====================================================================

class TypeEntreeForm(forms.ModelForm):
    """Permet de créer un nouveau type d'ENTRÉE à la volée
    (« quête », « offrande », ... ou tout autre libellé non prévu)."""

    class Meta:
        model = TypeEntree
        fields = ['libelle']
        widgets = {
            'libelle': forms.TextInput(attrs={
                'class': 'form-control', 'placeholder': "Type d'entrée. Ex : Quête, Offrande, Dîme...",
            }),
        }


class TypeSortieForm(forms.ModelForm):
    """Permet de créer un nouveau type de SORTIE à la volée
    (« charge fixe », « entretien », ... ou tout autre libellé non prévu)."""

    class Meta:
        model = TypeSortie
        fields = ['libelle']
        widgets = {
            'libelle': forms.TextInput(attrs={
                'class': 'form-control', 'placeholder': "Type de sortie. Ex : Charge fixe, Entretien, Frais de mission...",
            }),
        }


class _TypeFinanceCrudForm(forms.ModelForm):
    """Base du CRUD des types de la finance : libellé (1re lettre en majuscule,
    unique sans tenir compte de la casse) + case « Actif »."""

    class Meta:
        fields = ['libelle', 'actif']
        widgets = {
            'libelle': forms.TextInput(attrs={'class': 'form-control', 'maxlength': 100, 'autofocus': 'autofocus'}),
            'actif': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean_libelle(self):
        libelle = ' '.join((self.cleaned_data.get('libelle') or '').split())
        if not libelle:
            raise forms.ValidationError("Ce champ est obligatoire.")
        libelle = libelle[0].upper() + libelle[1:]
        doublons = self._meta.model.objects.filter(libelle__iexact=libelle)
        if self.instance.pk:
            doublons = doublons.exclude(pk=self.instance.pk)
        if doublons.exists():
            raise forms.ValidationError("Ce libellé existe déjà.")
        return libelle


class TypeEntreeCrudForm(_TypeFinanceCrudForm):
    class Meta(_TypeFinanceCrudForm.Meta):
        model = TypeEntree


class TypeSortieCrudForm(_TypeFinanceCrudForm):
    class Meta(_TypeFinanceCrudForm.Meta):
        model = TypeSortie


# Champs de montant : 12 chiffres entiers + 2 décimales (max_digits=14 en base).
# « 999 999 999 999,99 » = 18 caractères ; 28ch laisse la place du texte et du cadre.
MONTANT_MAXLENGTH = 18
MONTANT_STYLE = 'width:28ch;max-width:100%;'


class MontantField(forms.DecimalField):
    """Montant saisi avec séparateur de milliers (« 12 000 000 ») : les espaces
    (y compris insécables) sont retirés et la virgule devient un point avant
    la validation décimale habituelle."""

    def to_python(self, value):
        if isinstance(value, str):
            value = re.sub(r'\s+', '', value).replace(',', '.')
        return super().to_python(value)


class TresorerieForm(DateFormatModelForm):
    """Formulaire d'un mouvement de trésorerie.

    `sens` permet d'afficher le formulaire sous forme de colonne :
      - 'debit'  : seul le montant « entrée » est présent ;
      - 'credit' : seul le montant « dépense » est présent ;
      - None     : comportement historique (les deux montants).
    """

    class Meta:
        model = Tresorerie
        fields = [
            'date', 'type_entree', 'type_sortie', 'libelle', 'entree', 'depense',
            'piece_justificative', 'observation',
        ]
        field_classes = {'entree': MontantField, 'depense': MontantField}
        widgets = {
            'type_entree': forms.Select(attrs={'class': 'form-select'}),
            'type_sortie': forms.Select(attrs={'class': 'form-select'}),
            # Texte (et non « number ») pour pouvoir afficher « 12 000 000 » ;
            # le formatage en direct est fait par le JS de tresorerie_form.html.
            # Largeur et maxlength : 12 chiffres + séparateurs + 2 décimales
            # (« 999 999 999 999,99 ») tiennent entièrement dans le champ.
            'entree': forms.TextInput(attrs={'inputmode': 'decimal', 'autocomplete': 'off',
                                             'data-montant': '1', 'placeholder': '0',
                                             'maxlength': MONTANT_MAXLENGTH, 'style': MONTANT_STYLE}),
            'depense': forms.TextInput(attrs={'inputmode': 'decimal', 'autocomplete': 'off',
                                              'data-montant': '1', 'placeholder': '0',
                                              'maxlength': MONTANT_MAXLENGTH, 'style': MONTANT_STYLE}),
        }

    def __init__(self, *args, sens=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.sens = sens
        # Colonne Débit (entrée) : TypeEntree seulement ; colonne Crédit (sortie) : TypeSortie seulement.
        if sens == 'debit':
            self.fields.pop('depense', None)
            self.fields.pop('type_sortie', None)
        elif sens == 'credit':
            self.fields.pop('entree', None)
            self.fields.pop('type_entree', None)
        if 'type_entree' in self.fields:
            self.fields['type_entree'].queryset = TypeEntree.objects.filter(actif=True)
            self.fields['type_entree'].empty_label = "— Choisir un type d'entrée —"
            self.fields['type_entree'].label = "Type d'entrée"
        if 'type_sortie' in self.fields:
            self.fields['type_sortie'].queryset = TypeSortie.objects.filter(actif=True)
            self.fields['type_sortie'].empty_label = "— Choisir un type de sortie —"
            self.fields['type_sortie'].label = "Type de sortie"
        if sens == 'debit':
            self.fields['type_entree'].required = True
        elif sens == 'credit':
            self.fields['type_sortie'].required = True
        for montant in ('entree', 'depense'):
            if montant in self.fields:
                self.fields[montant].widget.attrs.setdefault('min', 0)
        for name, field in self.fields.items():
            if field is None or name in ('type_entree', 'type_sortie'):
                continue
            existing = field.widget.attrs.get('class', '')
            if not isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs['class'] = f"{existing} form-control".strip()

    def clean(self):
        cleaned_data = super().clean()
        if self.sens in ('debit', 'credit'):
            champ = 'entree' if self.sens == 'debit' else 'depense'
            montant = cleaned_data.get(champ)
            if champ not in self.errors and (montant is None or montant <= 0):
                self.add_error(champ, "Saisissez un montant supérieur à zéro.")
            return cleaned_data
        entree = cleaned_data.get('entree') or 0
        depense = cleaned_data.get('depense') or 0
        if entree > 0 and not cleaned_data.get('type_entree'):
            self.add_error('type_entree', "Choisissez le type d'entrée.")
        if depense > 0 and not cleaned_data.get('type_sortie'):
            self.add_error('type_sortie', "Choisissez le type de sortie.")
        if entree == 0 and depense == 0:
            raise forms.ValidationError(
                "Renseignez un montant en entrée ou en dépense (les deux ne peuvent pas être à zéro)."
            )
        if entree > 0 and depense > 0:
            raise forms.ValidationError(
                "Un mouvement ne peut pas être à la fois une entrée et une dépense : "
                "saisissez deux lignes distinctes."
            )
        return cleaned_data

    def save(self, commit=True):
        mouvement = super().save(commit=False)
        # Une seule colonne est renseignée : l'autre montant est remis à zéro
        # (utile en modification, si l'on bascule de débit à crédit).
        if self.sens == 'debit':
            mouvement.depense = 0
            mouvement.type_sortie = None
        elif self.sens == 'credit':
            mouvement.entree = 0
            mouvement.type_entree = None
        if commit:
            mouvement.save()
        return mouvement



# =====================================================================
#  ENGAGEMENTS COLLECTIFS : engagement (père) + personnes inscrites (fils)
# =====================================================================

class EngagementForm(DateFormatModelForm):
    """Formulaire de l'engagement (père) : date, type d'entrée, objectif,
    libellé et montant global visé."""

    class Meta:
        model = Engagement
        # Le type d'entrée n'est PAS un champ du formulaire : il vaut toujours « Engagement »
        # (posé par la vue), masqué et non modifiable par l'utilisateur.
        fields = [
            'date_engagement', 'objectif_engag', 'libelle_engag',
            'montant_global', 'piece_justificative', 'observation',
        ]
        field_classes = {'montant_global': MontantField}
        widgets = {
            'montant_global': forms.TextInput(attrs={
                'inputmode': 'decimal', 'autocomplete': 'off', 'data-montant': '1', 'placeholder': '0',
                'maxlength': MONTANT_MAXLENGTH, 'style': MONTANT_STYLE,
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['montant_global'].widget.attrs.setdefault('min', 0)
        for name, field in self.fields.items():
            existing = field.widget.attrs.get('class', '')
            if not isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs['class'] = f"{existing} form-control".strip()

    def clean_montant_global(self):
        montant = self.cleaned_data.get('montant_global')
        if montant is None or montant <= 0:
            raise forms.ValidationError("Saisissez un montant global supérieur à zéro.")
        return montant


def _formater_telephone(valeur):
    """« 0505050505 » -> « 05 05 05 05 05 » (format attendu par le projet).
    Une valeur qui n'a pas 10 chiffres est renvoyée telle quelle et sera
    refusée par le validateur de format."""
    chiffres = re.sub(r'\D', '', valeur or '')
    if len(chiffres) == 10:
        return ' '.join(chiffres[i:i + 2] for i in range(0, 10, 2))
    return (valeur or '').strip()


class PersonneEngagementPopupForm(forms.Form):
    """Saisie dans la fenêtre (popup) : inscrire une personne à l'engagement
    et/ou enregistrer un versement.

    - `personne_id` renseigné : personne déjà inscrite à CET engagement
      (mise à jour de ses données et/ou nouveau versement) ;
    - sinon : nouvelle inscription (si le nom complet existe déjà dans
      l'engagement, la saisie est refusée pour éviter un doublon).

    Le versement est facultatif ; s'il est saisi, il ne peut pas dépasser le
    reste à verser de la personne. Le cumul (`MontanTotalVerse`) et le statut
    sont calculés par le modèle, jamais saisis.
    """

    personne_id = forms.IntegerField(required=False, widget=forms.HiddenInput())
    nom_pie = forms.CharField(max_length=100, label="Nom")
    prenom_pie = forms.CharField(max_length=150, required=False, label="Prénoms")
    telephone_pie = forms.CharField(max_length=20, required=False, label="Téléphone")
    montant_pers_engag = MontantField(max_digits=14, decimal_places=2, label="Montant engagé")
    date_versement = forms.DateField(
        required=False, input_formats=['%d/%m/%Y', '%Y-%m-%d'], label="Date du versement",
    )
    montant_verse = MontantField(max_digits=14, decimal_places=2, required=False, label="Montant versé")

    def __init__(self, *args, engagement=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.engagement = engagement
        self.personne = None

    def clean_nom_pie(self):
        nom = re.sub(r'\s+', ' ', self.cleaned_data.get('nom_pie') or '').strip().upper()
        if not nom:
            raise forms.ValidationError("Le nom est obligatoire.")
        return nom

    def clean_prenom_pie(self):
        return re.sub(r'\s+', ' ', self.cleaned_data.get('prenom_pie') or '').strip().upper()

    def clean_telephone_pie(self):
        tel = _formater_telephone(self.cleaned_data.get('telephone_pie'))
        if tel:
            validate_optional_phone(tel)
        return tel

    def clean_montant_pers_engag(self):
        montant = self.cleaned_data.get('montant_pers_engag')
        if montant is None or montant <= 0:
            raise forms.ValidationError("Saisissez un montant engagé supérieur à zéro.")
        return montant

    def clean_montant_verse(self):
        montant = self.cleaned_data.get('montant_verse')
        if montant is not None and montant < 0:
            raise forms.ValidationError("Le montant versé ne peut pas être négatif.")
        return montant

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        engagement = self.engagement
        personne_id = data.get('personne_id')
        if personne_id:
            self.personne = PersonneInscriteEngag.objects.filter(
                pk=personne_id, engagement=engagement).first()
            if self.personne is None:
                raise forms.ValidationError("Cette personne n'est pas inscrite à cet engagement.")
        nom_complet = PersonneInscriteEngag.construire_nom_complet(data['nom_pie'], data.get('prenom_pie'))
        doublon = PersonneInscriteEngag.objects.filter(
            engagement=engagement, nom_complet_pie__iexact=nom_complet)
        if self.personne is not None:
            doublon = doublon.exclude(pk=self.personne.pk)
        if doublon.exists():
            raise forms.ValidationError(
                f"« {nom_complet} » est déjà inscrit(e) à cet engagement : "
                "recherchez-la dans la liste pour lui ajouter un versement.")

        montant_engage = data['montant_pers_engag']
        deja_verse = self.personne.montant_total_verse if self.personne else 0
        if montant_engage < deja_verse:
            self.add_error('montant_pers_engag',
                           f"Ce montant est inférieur à ce qui a déjà été versé ({deja_verse:,.0f}).".replace(',', ' '))
        montant_verse = data.get('montant_verse')
        if montant_verse:
            reste = montant_engage - deja_verse
            if montant_verse > reste:
                self.add_error('montant_verse',
                               f"Le versement dépasse le reste à verser par cette personne ({max(reste, 0):,.0f}).".replace(',', ' '))
            if not data.get('date_versement'):
                data['date_versement'] = date.today()
        return data


# =====================================================================
#  RÉSERVATION DE SALLES
# =====================================================================

def _formater_montant(valeur):
    """12000 -> « 12 000 » ; 12000.5 -> « 12 000,50 » (affichage en lecture seule)."""
    try:
        v = Decimal(valeur or 0)
    except Exception:
        return '0'
    if v == v.to_integral_value():
        return f"{v:,.0f}".replace(',', ' ')
    return f"{v:,.2f}".replace(',', ' ').replace('.', ',')


class PrixlocationdeBaseForm(DateFormatModelForm):
    
    class Meta:
        model = PrixlocationdeBase
        fields = ['NomSalle', 'Climatisation', 'NatureProgramme', 'PrixLocation_Jour']
        field_classes = {'PrixLocation_Jour': MontantField}
        widgets = {
            'PrixLocation_Jour': forms.TextInput(attrs={
                'inputmode': 'decimal', 'autocomplete': 'off', 'data-montant': '1',
                'placeholder': '0', 'maxlength': MONTANT_MAXLENGTH, 'style': MONTANT_STYLE}),
        }

    def __init__(self, *args, eglise=None, **kwargs):
        super().__init__(*args, **kwargs)
        if eglise is not None and not self.instance.eglise_id:
            self.instance.eglise = eglise
        self.eglise = eglise or (self.instance.eglise if self.instance.eglise_id else None)
        salles = []
        if self.eglise is not None:
            salles = list(PrixlocationdeBase.objects.filter(eglise=self.eglise)
                          .order_by('NomSalle').values_list('NomSalle', flat=True).distinct())
        self.fields['NomSalle'].widget = DatalistTextInput(
            choices=salles, attrs={'placeholder': "Salle existante ou nouvelle salle..."})
        self.fields['NatureProgramme'].widget = DatalistTextInput(
            choices=NATURES_PROGRAMME_SUGGEREES,
            attrs={'placeholder': "Culte, mariage, réunion, formation..."})
        self.fields['PrixLocation_Jour'].help_text = "Forfait de location pour une journée (FCFA)."
        for champ in self.fields.values():
            if isinstance(champ.widget, (forms.CheckboxInput, forms.Select)):
                continue
            classes = champ.widget.attrs.get('class', '')
            if 'form-control' not in classes.split():
                champ.widget.attrs['class'] = f"{classes} form-control".strip()

    def clean_NomSalle(self):
        return ' '.join((self.cleaned_data.get('NomSalle') or '').split())

    def clean_NatureProgramme(self):
        return ' '.join((self.cleaned_data.get('NatureProgramme') or '').split())

    def clean_PrixLocation_Jour(self):
        prix = self.cleaned_data.get('PrixLocation_Jour')
        if prix is not None and prix < 0:
            raise forms.ValidationError("Le forfait journalier ne peut pas être négatif.")
        return prix or 0

    def clean(self):
        data = super().clean()
        salle, nature = data.get('NomSalle'), data.get('NatureProgramme')
        if salle and nature and self.eglise is not None:
            doublon = PrixlocationdeBase.objects.filter(
                eglise=self.eglise, NomSalle__iexact=salle, NatureProgramme__iexact=nature,
                Climatisation=data.get('Climatisation'))
            if self.instance.pk:
                doublon = doublon.exclude(pk=self.instance.pk)
            if doublon.exists():
                raise forms.ValidationError(
                    f"Un Forfait est déjà défini pour « {salle} » avec la nature « {nature} » "
                    f"et la climatisation « {data.get('Climatisation')} » : modifiez-le au lieu "
                    "d'en créer un second.")
        return data


class OptionLocationSalleForm(DateFormatModelForm):
    class Meta:
        model = OptionLocationSalle
        fields = ['libelle', 'prix_Jour']
        field_classes = {'prix_Jour': MontantField}
        widgets = {
            'prix_Jour': forms.TextInput(attrs={
                'inputmode': 'decimal', 'autocomplete': 'off', 'data-montant': '1',
                'placeholder': '0', 'maxlength': MONTANT_MAXLENGTH, 'style': MONTANT_STYLE}),
        }

    def __init__(self, *args, eglise=None, **kwargs):
        super().__init__(*args, **kwargs)
        if eglise is not None and not self.instance.eglise_id:
            self.instance.eglise = eglise
        self.eglise = eglise or (self.instance.eglise if self.instance.eglise_id else None)

    def clean_libelle(self):
        return ' '.join((self.cleaned_data.get('libelle') or '').split())

    def clean_prix_Jour(self):
        prix = self.cleaned_data.get('prix_Jour')
        if prix is not None and prix < 0:
            raise forms.ValidationError("Le prix par jour ne peut pas être négatif.")
        return prix or 0

    def clean(self):
        data = super().clean()
        libelle = data.get('libelle')
        if libelle and self.eglise is not None:
            doublon = OptionLocationSalle.objects.filter(eglise=self.eglise, libelle__iexact=libelle)
            if self.instance.pk:
                doublon = doublon.exclude(pk=self.instance.pk)
            if doublon.exists():
                self.add_error('libelle', "Une option portant ce libellé existe déjà pour cette église.")
        return data


class ReservationSalleForm(DateFormatModelForm):
   
    FORMAT_DATETIME = '%Y-%m-%dT%H:%M'

    # Champs d'AFFICHAGE (lecture seule, calculés) : hors modèle, désactivés.
    salle = forms.ChoiceField(label="Salle réservée", choices=())
    climatisation = forms.ChoiceField(
        label="Climatisation", required=False,
        choices=[('', "Choisir la climatisation...")] + PrixlocationdeBase.CHOICES_CLIMATISATION,
        help_text="Choisissez une salle pour afficher les climatisations tarifées.",
        widget=forms.Select(attrs={'data-placeholder': "Choisir la climatisation..."}),
    )
    prix_jour = MontantField(
        label="Prix journalier de la salle", required=False,
        widget=forms.TextInput(attrs={
            'inputmode': 'decimal', 'autocomplete': 'off', 'data-montant': '1',
            'placeholder': '0', 'maxlength': MONTANT_MAXLENGTH, 'style': MONTANT_STYLE,
        }),
        help_text="Tarif de base par jour ; modifiable en cas de négociation.",
    )
    # Durée informative : le prix de la salle se calcule par jour calendaire.
    heures_totales = forms.CharField(
        label="Durée indicative (heures)", required=False, disabled=True,
        widget=forms.TextInput(attrs={'inputmode': 'decimal', 'autocomplete': 'off'}),
        help_text="Calculée d'après les heures de début et de fin. La facturation est journalière.",
    )
    montant_total = forms.CharField(label="Montant total à payer", required=False, disabled=True)

    class Meta:
        model = ReservationSalle
        fields = [
             'demandeur', 'date_reservation',
            'datedebut_programme', 'datefin_programme', 'NatureProgramme',
            'MontantSalle', 'AvanceVerse', 'TotalPaye',
            'piece_justificative', 'observation','StatusDemande',
        ]
        field_classes = {
            'MontantSalle': MontantField, 'AvanceVerse': MontantField, 'TotalPaye': MontantField,
        }
        widgets = {
            'MontantSalle': forms.TextInput(attrs={
                'inputmode': 'decimal', 'autocomplete': 'off', 'data-montant': '1',
                'placeholder': '0', 'maxlength': MONTANT_MAXLENGTH, 'style': MONTANT_STYLE}),
            'StatusDemande': forms.Select(attrs={'class': 'form-select'}),
            'AvanceVerse': forms.TextInput(attrs={'inputmode': 'decimal', 'autocomplete': 'off',
                                                  'data-montant': '1', 'placeholder': '0',
                                                  'maxlength': MONTANT_MAXLENGTH, 'style': MONTANT_STYLE}),
            'TotalPaye': forms.TextInput(attrs={'inputmode': 'decimal', 'autocomplete': 'off',
                                                'data-montant': '1', 'placeholder': '0',
                                                'maxlength': MONTANT_MAXLENGTH, 'style': MONTANT_STYLE}),
            'observation': forms.TextInput(),
        }

    def __init__(self, *args, eglise=None, peut_statuer=False, **kwargs):
        super().__init__(*args, **kwargs)
        if eglise is not None and not self.instance.eglise_id:
            self.instance.eglise = eglise
        self.eglise = eglise or (self.instance.eglise if self.instance.eglise_id else None)
        self._options_existantes = {}
        if self.instance.pk:
            self._options_existantes = {
                ligne.option_id: ligne
                for ligne in self.instance.options_selectionnees.all()
                if ligne.option_id
            }
        self.options_catalogue = list(
            OptionLocationSalle.objects.filter(eglise=self.eglise).order_by('libelle')
        ) if self.eglise is not None else []
        self.options_affichees = []
        for option in self.options_catalogue:
            ligne = self._options_existantes.get(option.pk)
            nom_selection = f'selection_option_{option.pk}'
            nom_prix = f'prix_option_{option.pk}'
            self.fields[nom_selection] = forms.BooleanField(
                label=option.libelle, required=False,
                initial=bool(ligne),
                widget=forms.CheckboxInput(attrs={'class': 'form-check-input option-selection'}),
            )
            self.fields[nom_prix] = MontantField(
                label=f"Prix par jour — {option.libelle}", required=False,
                initial=ligne.prix_jour if ligne else option.prix_Jour,
                widget=forms.TextInput(attrs={
                    'inputmode': 'decimal', 'autocomplete': 'off', 'data-montant': '1',
                    'data-prix-option': str(option.pk), 'class': 'form-control',
                    'placeholder': '0', 'maxlength': MONTANT_MAXLENGTH, 'style': MONTANT_STYLE}),
            )
            self.options_affichees.append({
                'option': option, 'selection': self[nom_selection], 'prix': self[nom_prix],
            })

        # Statut de la demande : à la CRÉATION il est imposé « En attente » et non modifiable
        # (champ affiché mais désactivé : la valeur postée est ignorée par Django) ; ensuite
        # seuls les profils autorisés à statuer peuvent le changer.
        if not self.instance.pk:
            champ_statut = self.fields['StatusDemande']
            champ_statut.disabled = True
            champ_statut.initial = ReservationSalle.STATUT_EN_ATTENTE
            self.initial['StatusDemande'] = ReservationSalle.STATUT_EN_ATTENTE
        elif not peut_statuer:
            self.fields.pop('StatusDemande', None)

        # Date et heure : sélecteur natif du navigateur (type datetime-local).
        for nom in ('datedebut_programme', 'datefin_programme'):
            champ = self.fields[nom]
            champ.input_formats = [self.FORMAT_DATETIME, '%Y-%m-%dT%H:%M:%S', '%d/%m/%Y %H:%M']
            champ.widget = forms.DateTimeInput(
                attrs={'type': 'datetime-local', 'class': 'form-control'},
                format=self.FORMAT_DATETIME,
            )

        # Salle et nature : uniquement ce qui a un prix de base dans CETTE église.
        bases = []
        if self.eglise is not None:
            bases = list(PrixlocationdeBase.objects.filter(eglise=self.eglise)
                         .order_by('NomSalle', 'NatureProgramme'))
        self._bases = bases
        salles = list(dict.fromkeys(b.NomSalle for b in bases))
        natures = list(dict.fromkeys(b.NatureProgramme for b in bases))
        self.fields['salle'].choices = [('', "Choisir une salle...")] + [(x, x) for x in salles]
        self.fields['NatureProgramme'] = forms.ChoiceField(
            label=ReservationSalle._meta.get_field('NatureProgramme').verbose_name,
            choices=[('', "Choisir la nature du programme...")] + [(x, x) for x in natures],
        )
        self.fields['climatisation'].initial = self.instance.climatisation if self.instance.pk else ''
        if self.instance.pk:
            self.fields['prix_jour'].initial = _formater_montant(self.instance.PrixJour)
        self.fields['prix_jour_modifie'] = forms.BooleanField(
            required=False, initial=self.instance.PrixJourModifie,
            widget=forms.HiddenInput(),
        )
        if not bases:
            self.fields['salle'].help_text = (
                "Aucun Forfait de location n'est défini pour cette église : ajoutez-le d'abord dans "
                "Finance > Forfait de location.")
        if self.instance.pk and self.instance.NomSalle_id and not self.is_bound:
            self.initial['salle'] = self.instance.nom_salle
            self.initial['NatureProgramme'] = self.instance.NatureProgramme
            self.initial['climatisation'] = self.instance.climatisation
        # Affichage des valeurs calculées (mises à jour en direct par le navigateur).
        if self.instance.MontantSalle is not None:
            self.fields['MontantSalle'].initial = _formater_montant(self.instance.MontantSalle)
        self.fields['MontantSalle'].widget.attrs.update({'id': 'id_MontantSalle'})
        for nom, valeur in (
            ('heures_totales', self.instance.HeuresTotales),
            ('montant_total', self.instance.PrixLocation),
        ):
            if nom == 'heures_totales':
                self.fields[nom].initial = formater_heures(valeur) if self.instance.pk else ''
                continue  # modifiable : ni readonly ni tabindex
            self.fields[nom].initial = _formater_montant(valeur) if self.instance.pk else ''
            self.fields[nom].widget.attrs.update({'readonly': 'readonly', 'tabindex': '-1'})
        self.fields['prix_jour'].widget.attrs.update({'id': 'id_prix_jour'})
        self.fields['montant_total'].widget.attrs['class'] = 'fw-bold'

        for nom in ('MontantSalle', 'AvanceVerse', 'TotalPaye'):
            self.fields[nom].required = False
        self.fields['MontantSalle'].label = "Montant de la salle"
        self.fields['MontantSalle'].help_text = (
            "Montant proposé selon le prix journalier et les jours réservés ; vous pouvez le négocier."
        )
        self.fields['montant_salle_modifie'] = forms.BooleanField(
            required=False, initial=self.instance.MontantSalleModifie,
            widget=forms.HiddenInput(),
        )
        self.fields['TotalPaye'].help_text = (
            "Laissez vide ou à 0 si seule l'avance a été versée : le total payé sera alors égal à l'avance. "
            "Ce montant est versé en entrée dans la trésorerie quand la demande est validée."
        )
        if 'StatusDemande' in self.fields:
            self.fields['StatusDemande'].help_text = (
                "À la création, toute demande est « En attente » (non modifiable). "
                "Une demande « Validée » ne peut plus être modifiée ni supprimée."
                if not self.instance.pk else
                "Une demande « Validée » ne peut plus être modifiée ni supprimée."
            )
        for nom, champ in self.fields.items():
            if isinstance(champ.widget, (forms.CheckboxInput, forms.Select)):
                continue
            classes = champ.widget.attrs.get('class', '')
            if 'form-control' not in classes.split():
                champ.widget.attrs['class'] = f"{classes} form-control".strip()

    @property
    def tarifs(self):
        """Tarifs journaliers de l'église pour la sélection dans le navigateur."""
        return [{'id': b.pk, 'salle': b.NomSalle, 'nature': b.NatureProgramme,
                 'climatisation': b.Climatisation,
                 'climatisation_label': b.get_Climatisation_display(),
                 'prix_jour': str(b.PrixLocation_Jour)} for b in self._bases]

    def clean_demandeur(self):
        return ' '.join((self.cleaned_data.get('demandeur') or '').split())

    def clean_AvanceVerse(self):
        return self.cleaned_data.get('AvanceVerse') or 0

    def clean_TotalPaye(self):
        return self.cleaned_data.get('TotalPaye') or 0

    def clean_heures_totales(self):
        """Heures saisies à la main (virgule ou point) ; vide = calcul automatique."""
        return lire_heures(self.cleaned_data.get('heures_totales'))

    def clean(self):
        data = super().clean()
        salle, nature = data.get('salle'), data.get('NatureProgramme')
        base = None
        if salle and nature and self.eglise is not None:
            bases = [b for b in self._bases
                     if b.NomSalle.lower() == salle.lower()
                     and b.NatureProgramme.lower() == nature.lower()]
            if not bases:
                self.add_error(
                    'NatureProgramme',
                    f"Aucun Forfait de location n'est défini pour « {salle} » avec la nature « {nature} ». "
                    "Ajoutez-le dans Finance > Forfait de location.")
            elif len(bases) == 1 and not data.get('climatisation'):
                base = bases[0]
            else:
                base = next((b for b in bases
                             if b.Climatisation == data.get('climatisation')), None)
                if base is None:
                    self.add_error(
                        'climatisation',
                        "Choisissez la climatisation correspondant au tarif de la salle.")
            if base is not None:
                # La combinaison salle, nature et climatisation désigne le tarif hérité.
                self.instance.NomSalle = base
                data['NatureProgramme'] = base.NatureProgramme
        # La durée en heures reste informative ; la facturation est au jour.
        debut, fin = data.get('datedebut_programme'), data.get('datefin_programme')
        self.instance.HeuresTotales = ReservationSalle.calculer_heures(debut, fin)
        prix_jour = data.get('prix_jour')
        self.instance.PrixJourModifie = bool(data.get('prix_jour_modifie'))
        if base is not None:
            if self.instance.PrixJourModifie:
                if prix_jour is None:
                    self.add_error('prix_jour', "Saisissez le prix journalier négocié.")
                elif prix_jour < 0:
                    self.add_error('prix_jour', "Le prix journalier ne peut pas être négatif.")
                else:
                    self.instance.PrixJour = prix_jour
            else:
                self.instance.PrixJour = base.PrixLocation_Jour
        self.instance.MontantSalleModifie = bool(data.get('montant_salle_modifie'))
        self.instance.MontantSalle = (
            data.get('MontantSalle') if self.instance.MontantSalleModifie else None
        )
        options = []
        jours = ReservationSalle.jours_calendaires(debut, fin)
        for option in self.options_catalogue:
            nom_selection = f'selection_option_{option.pk}'
            nom_prix = f'prix_option_{option.pk}'
            if not data.get(nom_selection):
                continue
            prix = data.get(nom_prix)
            if prix is None:
                prix = option.prix_Jour
            if prix < 0:
                self.add_error(nom_prix, "Le prix par jour ne peut pas être négatif.")
                continue
            options.append((option, prix, jours))
        self.instance._options_a_enregistrer = options
        return data

    @property
    def options_json(self):
        return [
            {'id': option.pk, 'prix': str(
                self._options_existantes[option.pk].prix_jour
                if option.pk in self._options_existantes else option.prix_Jour
            )}
            for option in self.options_catalogue
        ]


# Suggestions de nature de programme (saisie libre toujours permise).
NATURES_PROGRAMME_SUGGEREES = (
    "Culte", "Mariage", "Baptême", "Réunion", "Formation", "Séminaire", "Conférence",
    "Concert", "Veillée de prière", "Funérailles", "Anniversaire", "Examen",
)


def lire_heures(brut):
    """Convertit une saisie d'heures (« 2 », « 1,5 », « 1.25 ») en Decimal à 2 décimales.
    Renvoie None si la saisie est vide ; lève ValidationError si elle est invalide."""
    texte = str(brut or '').replace('\u00a0', '').replace(' ', '').replace(',', '.')
    if texte == '':
        return None
    try:
        valeur = Decimal(texte)
    except Exception:
        raise forms.ValidationError("Saisissez un nombre d'heures valide (ex. 2 ou 1,5).")
    if not valeur.is_finite() or valeur <= 0:
        raise forms.ValidationError("Le nombre d'heures doit être supérieur à 0.")
    if valeur >= 1000000:
        raise forms.ValidationError("Le nombre d'heures est trop grand.")
    return valeur.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def formater_heures(valeur):
    """Heures pour une zone de saisie : « 2 », « 1,5 », « 1,25 » (sans séparateur de milliers)."""
    if valeur is None or valeur == '':
        return ''
    texte = format(Decimal(valeur).quantize(Decimal('0.01')), 'f').rstrip('0').rstrip('.')
    return (texte or '0').replace('.', ',')


class ProgrammeActiviteForm(DateFormatModelForm):
    """Saisie d'un programme d'activité (date, nature, responsable, modérateur).
    L'église n'est jamais saisie : elle vient du profil (voir views_programmes)."""

    class Meta:
        model = ProgrammeActivite
        fields = ['date_programmeActivite', 'nature_programmeActivite',
                  'NCResponsableProgrammeActivite', 'TitreResponsableProgrammeActivite',
                  'ContactResponsableProgrammeActivite', 'ModerateurProgrammeActivite']
        widgets = {
            'date_programmeActivite': forms.DateInput(attrs={'type': 'date'}),
        }

class CulteForm(DateFormatModelForm):
    """Saisie des informations d'un culte (orateur, thème, référence biblique, résumé).
    L'église n'est jamais saisie : elle vient du profil (voir views_cultes)."""

    class Meta:
        model = Culte
        fields = ['date_Culte', 'NomCompletOrateurCulte', 'FonctionOrateurCulte',
                  'ThemeTraiteCulte', 'RefBibliqueCulte', 'ResumeMessageCulte']
        widgets = {
            'date_Culte': forms.DateInput(attrs={'type': 'date'}),
            'RefBibliqueCulte': forms.Textarea(attrs={'rows': 2}),
            'ResumeMessageCulte': forms.Textarea(attrs={'rows': 5}),
        }


class SainteCeneForm(DateFormatModelForm):
    """Saisie des statistiques de participation à la Sainte Cène."""
    class Meta:
        model = SainteCene
        fields = ['DateSainteCene', 'NbreHommesSaintecenePri',
                  'NbreFemmesSaintecenePri', 'NbreTotalSaintecenePri']
        widgets = {'DateSainteCene': forms.DateInput(attrs={'type': 'date'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        champ_total = self.fields['NbreTotalSaintecenePri']
        champ_total.required = False
        champ_total.widget.attrs['readonly'] = 'readonly'

    def clean(self):
        cleaned_data = super().clean()
        hommes = cleaned_data.get('NbreHommesSaintecenePri')
        femmes = cleaned_data.get('NbreFemmesSaintecenePri')
        if hommes is not None and femmes is not None:
            total = hommes + femmes
            cleaned_data['NbreTotalSaintecenePri'] = total
            self.instance.NbreTotalSaintecenePri = total
        return cleaned_data


# =====================================================================
#  MODULE INVENTAIRES : Matériel, Inventaire (en-tête) et lignes d'inventaire
# =====================================================================

UNITES_MATERIEL_SUGGEREES = (
    "Unité", "Paire", "Lot", "Jeu", "Carton", "Paquet", "Mètre", "Litre", "Rouleau",
)


class MaterielForm(DateFormatModelForm):
    """CRUD du catalogue de matériel d'une église.

    L'église est imposée par le profil connecté (jamais par le navigateur). La désignation
    est unique par église (casse et espaces ignorés)."""

    class Meta:
        model = Materiel
        fields = ['code_materiel', 'designation', 'categorie', 'unite', 'description', 'actif']
        widgets = {
            'description': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, eglise=None, **kwargs):
        super().__init__(*args, **kwargs)
        if eglise is not None and not self.instance.eglise_id:
            self.instance.eglise = eglise
        self.eglise = eglise or (self.instance.eglise if self.instance.eglise_id else None)
        categories = []
        if self.eglise is not None:
            categories = [
                c for c in Materiel.objects.filter(eglise=self.eglise)
                .order_by('categorie').values_list('categorie', flat=True).distinct()
                if c and c != self.VALEUR_VIDE
            ]
        # On garde les attributs posés par le mixin (largeur, première lettre en majuscule).
        attrs_categorie = {**self.fields['categorie'].widget.attrs, 'placeholder': "Sonorisation, mobilier, cuisine..."}
        attrs_unite = {**self.fields['unite'].widget.attrs, 'placeholder': "Unité, paire, lot..."}
        self.fields['categorie'].widget = DatalistTextInput(choices=categories, attrs=attrs_categorie)
        self.fields['unite'].widget = DatalistTextInput(choices=UNITES_MATERIEL_SUGGEREES, attrs=attrs_unite)
        self.fields['code_materiel'].help_text = "Facultatif : code interne ou numéro d'étiquette."
        self.fields['actif'].help_text = "Décochez pour ne plus proposer ce matériel dans les nouveaux inventaires."
        for nom, champ in self.fields.items():
            if isinstance(champ.widget, (forms.CheckboxInput, forms.Select)):
                continue
            classes = champ.widget.attrs.get('class', '')
            if 'form-control' not in classes.split():
                champ.widget.attrs['class'] = f"{classes} form-control".strip()

    def clean_designation(self):
        designation = ' '.join((self.cleaned_data.get('designation') or '').split())
        if designation and self.eglise is not None:
            doublon = Materiel.objects.filter(eglise=self.eglise, designation__iexact=designation)
            if self.instance.pk:
                doublon = doublon.exclude(pk=self.instance.pk)
            if doublon.exists():
                raise forms.ValidationError(
                    f"Le matériel « {designation} » existe déjà : modifiez-le au lieu d'en créer un second.")
        return designation

    def clean_unite(self):
        return ' '.join((self.cleaned_data.get('unite') or '').split()) or 'Unité'


class InventaireForm(DateFormatModelForm):
   
    class Meta:
        model = Inventaire
        fields = ['evenement', 'date_inventaire', 'libelle', 'responsable', 'observation']
        widgets = {
            'observation': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, eglise=None, type_inventaire=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.eglise = eglise or (self.instance.eglise if self.instance.eglise_id else None)
        self.type_inventaire = type_inventaire or self.instance.type_inventaire
        creation = not self.instance.pk
        if self.type_inventaire == Inventaire.TYPE_BASE or not creation:
            self.fields.pop('evenement', None)
        else:
            champ = self.fields['evenement']
            champ.required = True
            champ.empty_label = "Sélectionner l'événement"
            champ.queryset = self._evenements_disponibles()
            champ.label_from_instance = lambda p: (
                f"{p.date_programmeActivite:%d/%m/%Y} — {p.nature_programmeActivite or 'Programme'}")
            champ.help_text = (
                "Seuls les événements sans inventaire avant sont proposés."
                if self.type_inventaire == Inventaire.TYPE_AVANT else
                "Seuls les événements qui ont un inventaire avant et pas encore d'inventaire après sont proposés."
            )
        # Valeurs proposées à la création (self.initial passe avant field.initial : il contient
        # déjà les valeurs vides de l'instance neuve, on le renseigne donc directement).
        if creation and not self.is_bound:
            if self.type_inventaire == Inventaire.TYPE_BASE and not self.initial.get('libelle'):
                self.initial['libelle'] = "Stock de référence"
            if not self.initial.get('date_inventaire'):
                self.initial['date_inventaire'] = timezone.localdate()
        self.fields['libelle'].widget.attrs.setdefault(
            'placeholder', "Ex. Avant le culte de Pâques" if self.type_inventaire == Inventaire.TYPE_AVANT
            else "Ex. Après le culte de Pâques" if self.type_inventaire == Inventaire.TYPE_APRES
            else "Ex. Stock de référence 2026")
        for nom, champ in self.fields.items():
            if isinstance(champ.widget, (forms.CheckboxInput, forms.Select)):
                continue
            classes = champ.widget.attrs.get('class', '')
            if 'form-control' not in classes.split():
                champ.widget.attrs['class'] = f"{classes} form-control".strip()

    def _evenements_disponibles(self):
        if self.eglise is None:
            return ProgrammeActivite.objects.none()

        def ids_avec(type_inventaire):
            return Inventaire.objects.filter(
                eglise=self.eglise, type_inventaire=type_inventaire, evenement__isnull=False,
            ).values('evenement_id')

        evenements = ProgrammeActivite.objects.filter(eglise=self.eglise)
        if self.type_inventaire == Inventaire.TYPE_AVANT:
            evenements = evenements.exclude(pk__in=ids_avec(Inventaire.TYPE_AVANT))
        else:
            evenements = evenements.filter(pk__in=ids_avec(Inventaire.TYPE_AVANT)).exclude(
                pk__in=ids_avec(Inventaire.TYPE_APRES))
        return evenements.order_by('-date_programmeActivite', '-id')

    def clean_libelle(self):
        return ' '.join((self.cleaned_data.get('libelle') or '').split())


class LigneInventaireForm(forms.ModelForm):

    class Meta:
        model = LigneInventaire
        fields = ['materiel', 'quantite_constatee', 'etat', 'motif_ecart', 'observation']
        widgets = {
            'quantite_constatee': forms.NumberInput(attrs={
                'min': 0, 'step': 1, 'class': 'form-control inv-qte', 'style': 'width:9ch;'}),
            'etat': forms.Select(attrs={'class': 'form-select', 'style': 'width:15ch;'}),
            'motif_ecart': forms.Select(attrs={'class': 'form-select', 'style': 'width:17ch;'}),
            'observation': forms.TextInput(attrs={
                'class': 'form-control', 'maxlength': 255, 'style': 'width:28ch;',
                'autocomplete': 'off'}),
        }

    def __init__(self, *args, eglise=None, materiels_exclus=(), materiels_autorises=None, **kwargs):
        super().__init__(*args, **kwargs)
        materiels = Materiel.objects.none()
        if eglise is not None:
            materiels = Materiel.objects.filter(eglise=eglise).order_by('designation')
        champ = self.fields['materiel']
        if self.instance.pk:
            champ.queryset = materiels
            champ.disabled = True
            champ.widget = forms.HiddenInput()
        else:
            champ.queryset = materiels.filter(actif=True).exclude(pk__in=list(materiels_exclus))
            if materiels_autorises is not None:
                # Inventaire après activité : on ne reprend que le matériel de l'inventaire avant.
                champ.queryset = champ.queryset.filter(pk__in=list(materiels_autorises))
            champ.empty_label = "— Choisir un matériel —"
            champ.widget.attrs.update({'class': 'form-select', 'style': 'width:30ch;'})
        self.fields['motif_ecart'].choices = [('', '—')] + list(LigneInventaire.MOTIF_CHOICES)

    def clean_observation(self):
        return ' '.join((self.cleaned_data.get('observation') or '').split())


class BaseLigneInventaireFormSet(forms.BaseInlineFormSet):
    """Refuse deux lignes pour le même matériel, avec un message clair en français."""

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        vus = set()
        for form in self.forms:
            if not hasattr(form, 'cleaned_data') or form.cleaned_data.get('DELETE'):
                continue
            materiel = form.cleaned_data.get('materiel')
            if materiel is None:
                continue
            if materiel.pk in vus:
                raise forms.ValidationError(
                    f"Le matériel « {materiel.designation} » apparaît deux fois dans cet inventaire.")
            vus.add(materiel.pk)


LigneInventaireFormSet = forms.inlineformset_factory(
    Inventaire, LigneInventaire,
    form=LigneInventaireForm, formset=BaseLigneInventaireFormSet,
    extra=3, can_delete=True,
)

# Inventaire avant / après activité : AUCUNE ligne vide affichée d'office. Le matériel se choisit,
# ligne par ligne, avec « Ajouter une ligne » (liste du matériel de l'église).
LigneInventaireActiviteFormSet = forms.inlineformset_factory(
    Inventaire, LigneInventaire,
    form=LigneInventaireForm, formset=BaseLigneInventaireFormSet,
    extra=0, can_delete=True,
)

#===== Ce formulaire enregistre ces données dans affectation des pasteurs mais en saisie libre (pas de ForeignKey) ============
class ChronologieHistoriqueForm(forms.ModelForm):
    """« Ajouter historique Chrono » : nom, prénom, date de début et date de fin tapés librement.
    Enregistré dans AFFECTATION sans pasteur (aucune liste de choix). L'église est imposée par la vue
    (profil connecté) ; seul le superutilisateur la choisit (choisir_eglise=True)."""

    anneedebut = forms.DateField(
        label="Date de début", required=True,
        input_formats=['%d/%m/%Y', '%Y-%m-%d'],
        widget=forms.DateInput(format='%d/%m/%Y', attrs={'type': 'text', 'placeholder': 'JJ/MM/AAAA', 'autocomplete': 'off'}),
    )
    anneefin = forms.DateField(
        label="Date de fin", required=False,
        input_formats=['%d/%m/%Y', '%Y-%m-%d'],
        widget=forms.DateInput(format='%d/%m/%Y', attrs={'type': 'text', 'placeholder': 'JJ/MM/AAAA (vide = en poste)', 'autocomplete': 'off'}),
    )
    fonction = forms.ChoiceField(
        label="Fonction", required=True,
        choices=Affectation.fonction_choices,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    class Meta:
        model = Affectation
        fields = ['nom_libre', 'prenom_libre','fonction', 'anneedebut', 'anneefin']
        labels = {'nom_libre': 'Nom', 'prenom_libre': 'Prénom', 'fonction': 'Fonction'}
        widgets = {
            'nom_libre': forms.TextInput(attrs={'placeholder': 'Nom', 'autocomplete': 'off'}),
            'prenom_libre': forms.TextInput(attrs={'placeholder': 'Prénom', 'autocomplete': 'off'}),
        }

    def __init__(self, *args, choisir_eglise=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['nom_libre'].required = True
        self.fields['prenom_libre'].required = True
        self.fields['fonction'].required = True
        if choisir_eglise:
            self.fields['eglise'] = forms.ModelChoiceField(
                queryset=Eglise.objects.order_by('nom_eglise'), required=True, label='Église',
                widget=Select2Widget(attrs={'data-placeholder': 'Rechercher une église...'}),
            )
            self.order_fields(['eglise', 'nom_libre', 'prenom_libre', 'fonction', 'anneedebut', 'anneefin'])

    def clean_nom_libre(self):
        return ' '.join((self.cleaned_data.get('nom_libre') or '').split())

    def clean_prenom_libre(self):
        return ' '.join((self.cleaned_data.get('prenom_libre') or '').split())

    def clean(self):
        cleaned = super().clean()
        debut, fin = cleaned.get('anneedebut'), cleaned.get('anneefin')
        if debut and fin and fin <= debut:
            self.add_error('anneefin', "La date de fin doit être strictement supérieure à la date de début.")
        return cleaned
