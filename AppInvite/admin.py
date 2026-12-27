from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from django.contrib.auth.forms import UserCreationForm
from AppInvite.models import *

# Register your models here.
# Personnalisation interface Admin
admin.site.site_header = "Gestion des invités EPBOMI"
admin.site.site_title = "Gestion des invités EPBOMI"
admin.site.index_title = "Gestion des invités EPBOMI"
admin.site.has_permission = lambda request: request.user.is_active and request.user.is_superuser


# Inline pour éditer le nom complet (Profil) directement depuis la fiche User
class ProfilInline(admin.StackedInline):
    model = Profil
    can_delete = False
    verbose_name_plural = "Profil (nom complet et église)"
    fk_name = 'user'


class AdminUserCreationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('username', 'password1', 'password2', 'first_name', 'last_name', 'email')

    class Media:
        js = ('AppInvite/password-generator.js',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Un SEUL bouton « Générer un mot de passe » : sous « Mot de passe » uniquement.
        # Le script password-generator.js ajoute un bouton sous chaque champ portant cette
        # classe ; la confirmation est remplie par le bouton du premier champ.
        self.fields['password1'].widget.attrs['class'] = 'password-generator-field'


# Personnalisation du UserAdmin pour gérer l'activation des comptes
class CustomUserAdmin(BaseUserAdmin):
    add_form = AdminUserCreationForm
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('username', 'password1', 'password2'),
        }),
        ('Informations personnelles', {
            'fields': ('first_name', 'last_name', 'email'),
        }),
    )
    inlines = (ProfilInline,)
    list_display = (
        'username', 'email', 'first_name', 'last_name',
        'role_profil', 'eglise_profil', 'is_active', 'date_joined',
    )
    list_filter = ('is_active', 'date_joined')
    search_fields = ('username', 'email', 'first_name', 'last_name')

    @admin.display(description='Rôle', ordering='profil__role')
    def role_profil(self, obj):
        profil = getattr(obj, 'profil', None)
        return profil.get_role_display() if profil else '-'

    @admin.display(description='Église', ordering='profil__eglise')
    def eglise_profil(self, obj):
        profil = getattr(obj, 'profil', None)
        return profil.eglise.nom_eglise if profil and profil.eglise else '-'

    def save_model(self, request, obj, form, change):
        password_changed = not change
        if change:
            previous_password = type(obj).objects.get(pk=obj.pk).password
            password_changed = previous_password != obj.password
        super().save_model(request, obj, form, change)
        obj._password_changed_by_admin = password_changed and not obj.is_superuser

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        if getattr(form.instance, '_password_changed_by_admin', False):
            profil, _ = Profil.objects.get_or_create(user=form.instance)
            profil.mot_de_passe_a_changer = True
            profil.save(update_fields=['mot_de_passe_a_changer'])
    
    def get_actions(self, request):
        actions = super().get_actions(request)
        actions['activate_users'] = (self.activate_users, 'activate_users', 'Activer les comptes sélectionnés')
        actions['deactivate_users'] = (self.deactivate_users, 'deactivate_users', 'Désactiver les comptes sélectionnés')
        return actions
    
    def activate_users(self, request, queryset):
        queryset.update(is_active=True)
        self.message_user(request, f'{queryset.count()} compte(s) activé(s) avec succès.')
    activate_users.short_description = "Activer les comptes sélectionnés"
    
    def deactivate_users(self, request, queryset):
        queryset.update(is_active=False)
        self.message_user(request, f'{queryset.count()} compte(s) désactivé(s).')
    deactivate_users.short_description = "Désactiver les comptes sélectionnés"


# Ré-enregistrer le User avec la personnalisation
admin.site.unregister(User)
admin.site.register(User, CustomUserAdmin)


# Admin pour les sous-menus en ligne
class SousMenuInline(admin.TabularInline):
    model = SousMenu
    extra = 1
    fields = ['nom', 'url', 'ordre', 'actif']


# Admin pour les menus avec sous-menus
class MenuAdmin(admin.ModelAdmin):
    list_display = ['nom', 'icon', 'ordre', 'actif', 'get_sous_menus_count']
    list_filter = ['actif', 'ordre']
    search_fields = ['nom']
    ordering = ['ordre']
    inlines = [SousMenuInline]
    
    def get_sous_menus_count(self, obj):
        return obj.sous_menus.count()
    get_sous_menus_count.short_description = "Sous-menus"

"""
admin.site.register(Menus, MenuAdmin)
admin.site.register(SousMenu)
admin.site.register(Invite)
admin.site.register(Pasteur)
admin.site.register(Eglise)
admin.site.register(EgliseMaison)
admin.site.register(Deces)
admin.site.register(Affectation)
admin.site.register(ChronoPastoral)
admin.site.register(Discipline)
admin.site.register(EnfantAdoptif)
admin.site.register(MinistereAuSeinEglise)
admin.site.register(MinistereDepartement)
admin.site.register(ParcoursMissionnaire)
admin.site.register(Profil)
admin.site.register(AutorisationSousMenu)
admin.site.register(CoursBapteme)
admin.site.register(SessionCoursBapteme)
admin.site.register(SessionDiscipolat)
admin.site.register(Baptise)
admin.site.register(Discipolat)
admin.site.register(TypeEntree)
admin.site.register(TypeSortie)
admin.site.register(Tresorerie)
admin.site.register(Bilan)
admin.site.register(Engagement)
admin.site.register(PersonneInscriteEngag)
admin.site.register(VersementPersonneEngag)

"""


@admin.register(Membre)
class MembreAdmin(admin.ModelAdmin):
    list_display = ('nom_complet', 'nom_eglise', 'sexe', 'Tel1', 'commune', 'ministere_abrege')
    list_filter = (('eglise', admin.RelatedOnlyFieldListFilter),)
    search_fields = ('nom_complet', 'nom', 'prenoms', 'eglise__nom_eglise')
    search_help_text = "Recherche par nom du membre ou par nom de l'église"
    list_select_related = ('eglise',)

    @admin.display(description='Église', ordering='eglise__nom_eglise')
    def nom_eglise(self, obj):
        return obj.eglise.nom_eglise if obj.eglise else '-'


@admin.register(ReservationSalle)
class ReservationSalleAdmin(admin.ModelAdmin):
    """Réservations de salles. Une demande « Validée » est en lecture seule et ne peut
    pas être supprimée ici non plus (règle métier du modèle)."""
    list_display = ('date_reservation', 'eglise', 'NomSalle', 'NatureProgramme', 'demandeur',
                    'datedebut_programme', 'datefin_programme', 'StatusDemande', 'TotalPaye')
    list_filter = ('StatusDemande', 'eglise')
    search_fields = ('NomSalle__NomSalle', 'NatureProgramme', 'demandeur')
    list_select_related = ('eglise', 'NomSalle')
    # Prix journalier, jours, heures indicatives et montant total sont calculés à l'enregistrement.
    readonly_fields = ('reste_a_payer', 'date_validation', 'mouvement', 'ValiderPar',
                       'PrixJour', 'PrixJourModifie', 'HeuresTotales', 'PrixLocation')

    def has_change_permission(self, request, obj=None):
        if obj is not None and obj.est_validee:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.est_validee:
            return False
        return super().has_delete_permission(request, obj)

    def get_actions(self, request):
        # La suppression en masse contournerait la règle « validée = figée ».
        actions = super().get_actions(request)
        actions.pop('delete_selected', None)
        return actions


@admin.register(PrixlocationdeBase)
class PrixlocationdeBaseAdmin(admin.ModelAdmin):
    """Prix de location de base journalier (salle + nature de programme) par église."""
    list_display = ('eglise', 'NomSalle', 'NatureProgramme', 'PrixLocation_Jour')
    list_filter = ('eglise',)
    search_fields = ('NomSalle', 'NatureProgramme')
    list_select_related = ('eglise',)


@admin.register(AutorisationRole)
class AutorisationRoleAdmin(admin.ModelAdmin):
    """Droits par profil. L'écran « Droits par profil » de l'application est plus pratique
    (grille complète) ; cette vue sert au contrôle et aux corrections ponctuelles."""
    list_display = ('role', 'sous_menu', 'peut_lire', 'peut_creer', 'peut_modifier', 'peut_supprimer')
    list_filter = ('role',)
    search_fields = ('sous_menu__nom', 'sous_menu__url')
    list_select_related = ('sous_menu',)


# --- Module Inventaires -------------------------------------------------------------------
class LigneInventaireInline(admin.TabularInline):
    model = LigneInventaire
    extra = 0
    autocomplete_fields = ()


@admin.register(Materiel)
class MaterielAdmin(admin.ModelAdmin):
    list_display = ('designation', 'categorie', 'unite', 'actif', 'eglise')
    list_filter = ('eglise', 'actif')
    search_fields = ('designation', 'code_materiel', 'categorie')
    list_select_related = ('eglise',)


@admin.register(Inventaire)
class InventaireAdmin(admin.ModelAdmin):
    list_display = ('libelle', 'type_inventaire', 'date_inventaire', 'evenement', 'eglise')
    list_filter = ('type_inventaire', 'eglise')
    search_fields = ('libelle', 'responsable')
    list_select_related = ('eglise', 'evenement')
    inlines = [LigneInventaireInline]



@admin.register(Culte)
class CulteAdmin(admin.ModelAdmin):
    list_display = ('date_Culte', 'eglise', 'NomCompletOrateurCulte', 'ThemeTraiteCulte')
    list_filter = ('eglise',)
    search_fields = ('NomCompletOrateurCulte', 'ThemeTraiteCulte', 'RefBibliqueCulte')
    list_select_related = ('eglise',)
    date_hierarchy = 'date_Culte'
