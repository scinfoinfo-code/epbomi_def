import re
from decimal import Decimal, ROUND_HALF_UP
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.db import models, transaction
from django.db.models.functions import Upper
from django.db.models import Q
from django.core.validators import MinValueValidator, RegexValidator
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.functional import cached_property
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver


def index_recherche(champ, nom):
    """Index « trigramme » (extension PostgreSQL pg_trgm) pour les recherches
    `icontains` (« contient le texte, sans tenir compte des majuscules »).

    Django traduit `champ__icontains='x'` en `UPPER(champ) LIKE UPPER('%x%')` : un
    index classique ne sert à rien avec un « % » en tête, d'où cet index GIN
    sur UPPER(champ). Voir la migration 0019 (qui active pg_trgm et qui ne fait
    rien si la base n'est pas PostgreSQL)."""
    return GinIndex(OpClass(Upper(champ), name='gin_trgm_ops'), name=nom)


def validate_phone_max_digits(value):
    """Valide qu'un numéro de téléphone/contact ne contient pas plus de 15 chiffres.

    On ne compte que les chiffres (les espaces, tirets, points et le signe '+'
    éventuel sont ignorés), afin de rester tolérant sur le format de saisie
    tout en respectant la limite internationale (norme E.164) de 15 chiffres.
    """
    if not value:
        return
    digits = re.sub(r'\D', '', str(value))
    if len(digits) > 15:
        raise ValidationError(
            "Le numéro de téléphone/contact ne doit pas dépasser 15 chiffres "
            "(%(count)d chiffres saisis)." % {'count': len(digits)}
        )


def validate_optional_phone(value):
    if value in (None, '', 'Aucun'):
        return
    if not re.fullmatch(r'\d{2}(\s\d{2}){4}', str(value)):
        raise ValidationError("Le numéro doit être au format 05 05 05 05 05")


code_cellule_validator = RegexValidator(
    regex=r'^[A-Za-z0-9]{1,8}$',
    message="Le code cellule doit contenir de 1 à 8 caractères "
            "alphanumériques (lettres et/ou chiffres, sans espace ni "
            "caractère spécial). Exemple : CEL0001.",
)


# Create your models here.
#=============== Menu =========  2 Classes : Menu et SousMenu

class Menus(models.Model):
    nom    = models.CharField(max_length=100)
    icon   = models.CharField(max_length=50)
    ordre  = models.IntegerField(default=0)
    actif  = models.BooleanField(default=True)

    class Meta:
        ordering = ['ordre']

class SousMenu(models.Model):
    menu   = models.ForeignKey(Menus, on_delete=models.CASCADE, related_name='sous_menus')
    nom    = models.CharField(max_length=100)
    url    = models.CharField(max_length=255)
    ordre  = models.IntegerField(default=0)
    actif  = models.BooleanField(default=True)

    class Meta:
        ordering = ['ordre']

    # Rubriques du menu qui sont des ÉTATS / RAPPORTS imprimables : elles s'ouvrent dans un
    # nouvel onglet du navigateur (l'application reste ouverte dans l'onglet d'origine).
    FRAGMENTS_ETAT = ('/rapports/', '/pdf/', '/etat/', '/etat-', '/imprimer')

    @property
    def ouvre_nouvel_onglet(self):
        url = (self.url or '').lower()
        return any(f in url for f in self.FRAGMENTS_ETAT)


ACTIONS_CRUD = ('lire', 'creer', 'modifier', 'supprimer')


class AutorisationSousMenu(models.Model):
    """ANCIEN système (droits par utilisateur, profil Opérateur église uniquement).

    Conservé pour l'historique : il n'est plus utilisé pour contrôler l'accès. Les
    droits se règlent désormais PAR PROFIL (rôle) dans AutorisationRole ; la migration
    0037 a repris ces anciennes autorisations dans le profil Opérateur église.
    """
    profil = models.ForeignKey(
        'Profil', on_delete=models.CASCADE, related_name='autorisations_sous_menu'
    )
    sous_menu = models.ForeignKey(
        SousMenu, on_delete=models.CASCADE, related_name='autorisations'
    )
    peut_creer = models.BooleanField(default=False, verbose_name='Créer')
    peut_lire = models.BooleanField(default=False, verbose_name='Lire')
    peut_modifier = models.BooleanField(default=False, verbose_name='Modifier')

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['profil', 'sous_menu'],
                name='unique_autorisation_profil_sous_menu',
            ),
        ]
        verbose_name = 'Autorisation de sous-menu'
        verbose_name_plural = 'Autorisations de sous-menu'

# =========================  25 classes de gestion des données de l'application AppInvite (EPBOMI)=========================

#****************************************************************
#               Invites
#****************************************************************

class ProgrammeAccueil(models.Model):
    """En-tête d'enregistrement : un programme saisi UNE fois, les invités s'y rattachent."""
    eglise = models.ForeignKey('Eglise', on_delete=models.CASCADE, null=True, blank=True,
                               related_name='programmes_accueil', verbose_name="Église")
    date_programme = models.DateField(verbose_name="Date du programme")
    nom_programme = models.CharField(max_length=100, verbose_name="Nom du programme")
    natureprogramme = models.CharField(max_length=50, default='Aucun', verbose_name="Nature du programme")
    enregistre_par = models.CharField(max_length=100, blank=True, default='')
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "PROGRAMMES_ACCUEIL"
        ordering = ['-date_programme', '-id']
        constraints = [models.UniqueConstraint(
            fields=['eglise', 'date_programme', 'nom_programme', 'natureprogramme'],
            name='programme_accueil_unique')]

    def __str__(self):
        return f"{self.nom_programme} du {self.date_programme:%d/%m/%Y}"

    @classmethod
    def pour(cls, eglise, date_programme, nom_programme, natureprogramme, auteur=''):
        """Retrouve l'en-tête correspondant, ou le crée."""
        return cls.objects.get_or_create(
            eglise=eglise, date_programme=date_programme,
            nom_programme=nom_programme or 'Aucun', natureprogramme=natureprogramme or 'Aucun',
            defaults={'enregistre_par': auteur[:100]})[0]


class Invite(models.Model):

    VALEUR_PAR_DEFAUT = "Aucun"

    sexe = [
        ('M', 'Masculin'),
        ('F', 'Féminin'),
    ]
    SITUATION_MATRIMONIALE = [
        ('ENFANT', 'Enfant'),
        ('ADOLESCENT', 'Adolescent'),
        ('CELIBATAIRE', 'Célibataire'),
        ('CONCUBINAGE', 'Concubinage'),
        ('MARIE', 'Marié(e)'),
        ('DIVORCE', 'Divorcé(e)'),
        ('VEUF', 'Veuf / Veuve'),
    ]
    GROUPESANGUIN = [
        ('NC', 'NC'),
        ('O+', 'O+'),
        ('O-', 'O-'),
        ('A+', 'A+'),
        ('A-', 'A-'),
        ('AB+', 'AB+'),
        ('AB-', 'AB-'),
        ('B+', 'B+'),
        ('B-', 'B-'),
    ]
    
    NATURE_PROGRAMME = [
        ('CULTE', 'Culte'),
        ('PROGRAMME SPECIAL', 'Programme Spécial'),
        ('SEPTENTRION 3', 'Septentrion 3'),
        ('CIAMEL', 'Ciamel'),
        ('REUNION', 'Réunion'),
        ('CONFERENCE', 'Conférence'),
        ('SEMINAIRE', 'Séminaire'),
        ('ATELIER', 'Atelier'),
        ('AUTRE', 'Autre'),
    ]
    # Renommée en majuscules (au lieu de "nom_programme") pour ne pas être
    # écrasée par le champ modèle du même nom une fois la classe construite :
    # `Invite.NOM_PROGRAMME` reste ainsi utilisable depuis l'extérieur (ex.
    # dans AppInvite/form.py) pour peupler la liste de suggestions.
    NOM_PROGRAMME = [
        ('Culte du dimanche', 'Culte du dimanche'),
        ('Culte du Mardi', 'Culte du Mardi'),
        ('Culte Spécial', 'Culte spécial'),
        ('Septentrion 3','SEPTENTRION 3'),
        ('ciamel', 'CIAMEL'),
        ('Veillée de prière', 'Veillée de prière'),
        ('Réunion de la communauté', 'Réunion de la communauté'),
        ('Conférence', 'Conférence'),
        ('Séminaire', 'Séminaire'),
        ('Atelier', 'Atelier'),
        ('Autre', 'Autre'),
    ]
    
    CATEGORIE_INVITE = [
        ('ADULTE', 'Adulte'),
        ('JEUNE', 'Jeune'),
        ('ADOLESCENT', 'Adolescent'),
        ('ENFANT', 'Enfant'),
    ]
    
    groupe_ethnique = [
        ('ABE', 'Abé'),
        ('ABIDJI', 'Abidji'),
        ('ABRON', 'Abron'),
        ('ADJOUKROU', 'Adjoukrou'),
        ('AGNI', 'Agni'),
        ('AKE', 'Aké'),
        ('ALLADIAN', 'Alladian'),
        ('AKYÉ', 'Akyé'),
        ('ANUFO', 'Anufo'),
        ('ATTIÉ', 'Attié'),
        ('AVIKAM', 'Avikam'),
        ('BAOULÉ', 'Baoulé'),
        ('BAOULÉ DJIMINI', 'Baoulé Djimini'),
        ('BAKWE', 'Bakwe'),
        ('BÉTÉ', 'Bété'),
        ('BONON', 'Bonon'),
        ('DIDA', 'Dida'),
        ('DJIMINI', 'Djimini'),
        ('DJIMINI-KOUFI', 'Djimini-Koufi'),
        ('DIOULA', 'Dioula'),
        ('ÉBRIÉ', 'Ébrié'),
        ('EGA', 'Ega'),
        ('EHOTILÉ', 'Ehotilé'),
        ('ESSOUMA', 'Essouma'),
        ('FALAFOLA', 'Falafola'),
        ('FON', 'Fon'),
        ('GODIÉ', 'Godié'),
        ('GOURO(KWENI)', 'Gouro(Kweni)'),
        ('GUÉRÉ', 'Guéré'),
        ('KOULANGO', 'Koulango'),
        ('KOUYA', 'Kouya'),
        ('KRÉMÉ', 'Krémé'),
        ('KROBOU', 'Krobou'),
        ('KROUMEN', 'Kroumen'),
        ('LOBI', 'Lobi'),
        ('MAHOU', 'Mahou'),
        ('MALINKE', 'Malinké'),
        ('MANIE', 'Manie'),
        ('MBATO', 'Mbato'),
        ('MÉ', 'Mé'),
        ('MORÉ', 'Moré'),
        ('M’BATTO', 'M’batto'),
        ('M’BROU', 'M’Brou'),
        ('NÉYO', 'Néyo'),
        ('N’ZEMA', 'N’zema'),
        ('OUAN', 'Ouan'),
        ('SENOUFO', 'Senoufo'),
        ('TAGBANA', 'Tagbana'),
        ('TCHÉ', 'Tché'),
        ('TOURA', 'Toura'),
        ('WANÉ', 'Wané'),
        ('WE', 'Wê'),
        ('WOBE', 'Wobé'),
        ('YACOUBA(DAN)', 'Yacouba(Dan)'),
        ('YAOURÉ', 'Yaouré'),
        ('YOBOU', 'Yobou'),
        ('ZOHOU', 'Zohou')
    ]
    
    VILLES =[
        ('ABENGOUROU', 'ABENGOUROU'),
        ('ABIDJAN', 'ABIDJAN'),
        ('ABOBO', 'ABOBO'),
        ('ABOISSO', 'ABOISSO'),
        ('ADIAKÉ', 'ADIAKÉ'),
        ('ADJAMÉ', 'ADJAMÉ'),
        ('ADZOPÉ', 'ADZOPÉ'),
        ('AFFÉRY', 'AFFÉRY'),
        ('AGBOVILLE', 'AGBOVILLE'),
        ('AGNIBILÉKROU', 'AGNIBILÉKROU'),
        ('AGOU', 'AGOU'),
        ('AKOUPÉ', 'AKOUPÉ'),
        ('ALÉPÉ', 'ALÉPÉ'),
        ('ANOUMABA', 'ANOUMABA'),
        ('ANYAMA', 'ANYAMA'),
        ('ARRAH', 'ARRAH'),
        ('ASSINIE', 'ASSINIE'),
        ('ASSUÉFFRY', 'ASSUÉFFRY'),
        ('ATTÉCOUBÉ', 'ATTÉCOUBÉ'),
        ('ATTIEGOUAKRO', 'ATTIEGOUAKRO'),
        ('AYAMÉ', 'AYAMÉ'),
        ('AZAGUIÉ', 'AZAGUIÉ'),
        ('BAKO', 'BAKO'),
        ('BANGOLO', 'BANGOLO'),
        ('BASSAWA', 'BASSAWA'),
        ('BÉDIALA', 'BÉDIALA'),
        ('BÉOUMI', 'BÉOUMI'),
        ('BÉTTIÉ', 'BÉTTIÉ'),
        ('BIANKOUMA', 'BIANKOUMA'),
        ('BIN-HOUYÉ', 'BIN-HOUYÉ'),
        ('BINGERVILLE', 'BINGERVILLE'),
        ('BLOLÉQUIN', 'BLOLÉQUIN'),
        ('BOCANDA', 'BOCANDA'),
        ('BODOKRO', 'BODOKRO'),
        ('BONDOUKOU', 'BONDOUKOU'),
        ('BONGOUANOU', 'BONGOUANOU'),
        ('BONIÉRÉDOUGOU', 'BONIÉRÉDOUGOU'),
        ('BONON', 'BONON'),
        ('BONOUA', 'BONOUA'),
        ('BOOKO', 'BOOKO'),
        ('BOROTOU', 'BOROTOU'),
        ('BOTRO', 'BOTRO'),
        ('BOUAFLÉ', 'BOUAFLÉ'),
        ('BOUAKÉ', 'BOUAKÉ'),
        ('BOUNA', 'BOUNA'),
        ('BOUNDIALI', 'BOUNDIALI'),
        ('BROBO', 'BROBO'),
        ('BUYO', 'BUYO'),
        ('COCODY', 'COCODY'),
        ('DABAKALA', 'DABAKALA'),
        ('DABOU', 'DABOU'),
        ('DALOA', 'DALOA'),
        ('DANANÉ', 'DANANÉ'),
        ('DAOUKRO', 'DAOUKRO'),
        ('DIABO', 'DIABO'),
        ('DIANRA', 'DIANRA'),
        ('DIAWALA', 'DIAWALA'),
        ('DIDIÉVI', 'DIDIÉVI'),
        ('DIÉGONÉFLA', 'DIÉGONÉFLA'),
        ('DIKODOUGOU', 'DIKODOUGOU'),
        ('DIMBOKRO', 'DIMBOKRO'),
        ('DIOULATIÉDOUGOU', 'DIOULATIÉDOUGOU'),
        ('DIVO', 'DIVO'),
        ('DJEBONOUA', 'DJEBONOUA'),
        ('DJÈKANOU', 'DJÈKANOU'),
        ('DJIBROSSO', 'DJIBROSSO'),
        ('DOROPO', 'DOROPO'),
        ('DUALLA', 'DUALLA'),
        ('DUÉKOUÉ', 'DUÉKOUÉ'),
        ('ETTROKRO', 'ETTROKRO'),
        ('FACOBLY', 'FACOBLY'),
        ('FERKESSÉDOUGOU', 'FERKESSÉDOUGOU'),
        ('FOUMBOLO', 'FOUMBOLO'),
        ('FRESCO', 'FRESCO'),
        ('FRONAN', 'FRONAN'),
        ('GAGNOA', 'GAGNOA'),
        ('GBELEBAN', 'GBELEBAN'),
        ('GBOGUHÉ', 'GBOGUHÉ'),
        ('GBON', 'GBON'),
        ('GBONNÉ', 'GBONNÉ'),
        ('GOHITAFLA', 'GOHITAFLA'),
        ('GOULIA', 'GOULIA'),
        ('GRABO', 'GRABO'),
        ('GRAND-BASSAM', 'GRAND-BASSAM'),
        ('GRAND-BÉRÉBY', 'GRAND-BÉRÉBY'),
        ('GRAND-LAHOU', 'GRAND-LAHOU'),
        ('GRAND-ZATTRY', 'GRAND-ZATTRY'),
        ('GUÉYO', 'GUÉYO'),
        ('GUIBÉROUA', 'GUIBÉROUA'),
        ('GUIEMBÉ', 'GUIEMBÉ'),
        ('GUIGLO', 'GUIGLO'),
        ('GUINTÉGUÉLA', 'GUINTÉGUÉLA'),
        ('GUITRY', 'GUITRY'),
        ('HIRÉ', 'HIRÉ'),
        ('ISSIA', 'ISSIA'),
        ('JACQUEVILLE', 'JACQUEVILLE'),
        ('KANAKONO', 'KANAKONO'),
        ('KANI', 'KANI'),
        ('KANIASSO', 'KANIASSO'),
        ('KARAKORO', 'KARAKORO'),
        ('KASSÉRÉ', 'KASSÉRÉ'),
        ('KATIOLA', 'KATIOLA'),
        ('KOKOUMBO', 'KOKOUMBO'),
        ('KOLIA', 'KOLIA'),
        ('KOMBORODOUGOU', 'KOMBORODOUGOU'),
        ('KONG', 'KONG'),
        ('KONGASSO', 'KONGASSO'),
        ('KOONAN', 'KOONAN'),
        ('KORHOGO', 'KORHOGO'),
        ('KORO', 'KORO'),
        ('KOUASSI-DATÉKRO', 'KOUASSI-DATÉKRO'),
        ('KOUASSI-KOUASSIKRO', 'KOUASSI-KOUASSIKRO'),
        ('KOUIBLY', 'KOUIBLY'),
        ('KOUMASSI', 'KOUMASSI'),
        ('KOUMBALA', 'KOUMBALA'),
        ('KOUN-FAO', 'KOUN-FAO'),
        ('KOUNAHIRI', 'KOUNAHIRI'),
        ('KOUTO', 'KOUTO'),
        ('LAKOTA', 'LAKOTA'),
        ('LOGOUALÉ', 'LOGOUALÉ'),
        ('M’BAHIAKRO', 'M’BAHIAKRO'),
        ('M’BATTO', 'M’BATTO'),
        ('M’BENGUÉ', 'M’BENGUÉ'),
        ('MADINANI', 'MADINANI'),
        ('MAFÉRÉ', 'MAFÉRÉ'),
        ('MAN', 'MAN'),
        ('MANKONO', 'MANKONO'),
        ('MARCORY', 'MARCORY'),
        ('MASSALA', 'MASSALA'),
        ('MAYO', 'MAYO'),
        ('MÉAGUI', 'MÉAGUI'),
        ('MINIGNAN', 'MINIGNAN'),
        ('MORONDO', 'MORONDO'),
        ('N’DOUCI', 'N’DOUCI'),
        ('NAPIÉ', 'NAPIÉ'),
        ('NASSIAN', 'NASSIAN'),
        ('NIABLÉ', 'NIABLÉ'),
        ('NIAKARAMANDOUGOU', 'NIAKARAMANDOUGOU'),
        ('NIÉLLÉ', 'NIÉLLÉ'),
        ('NIOFOIN', 'NIOFOIN'),
        ('ODIENNÉ', 'ODIENNÉ'),
        ('OUANGOLODOUGOU', 'OUANGOLODOUGOU'),
        ('OUANINOU', 'OUANINOU'),
        ('OUELLÉ', 'OUELLÉ'),
        ('OUMÉ', 'OUMÉ'),
        ('OURAGAHIO', 'OURAGAHIO'),
        ('PLATEAU', 'PLATEAU'),
        ('PORT-BOUËT', 'PORT-BOUËT'),
        ('PRIKRO', 'PRIKRO'),
        ('RUBINO', 'RUBINO'),
        ('SAÏOUA', 'SAÏOUA'),
        ('SAKASSOU', 'SAKASSOU'),
        ('SAMATIGUILA', 'SAMATIGUILA'),
        ('SAN PEDRO', 'SAN PEDRO'),
        ('SANDÉGUÉ', 'SANDÉGUÉ'),
        ('SANGOUINÉ', 'SANGOUINÉ'),
        ('SARHALA', 'SARHALA'),
        ('SASSANDRA', 'SASSANDRA'),
        ('SATAMA-SOKORO', 'SATAMA-SOKORO'),
        ('SATAMA-SOKOURA', 'SATAMA-SOKOURA'),
        ('SÉGUÉLA', 'SÉGUÉLA'),
        ('SÉGUELON', 'SÉGUELON'),
        ('SEYDOUGOU', 'SEYDOUGOU'),
        ('SIFIÉ', 'SIFIÉ'),
        ('SIKENSI', 'SIKENSI'),
        ('SINÉMATIALI', 'SINÉMATIALI'),
        ('SINFRA', 'SINFRA'),
        ('SIPILOU', 'SIPILOU'),
        ('SIRASSO', 'SIRASSO'),
        ('SONGON', 'SONGON'),
        ('SOUBRÉ', 'SOUBRÉ'),
        ('TAABO', 'TAABO'),
        ('TABOU', 'TABOU'),
        ('TAFIRÉ', 'TAFIRÉ'),
        ('TAÏ', 'TAÏ'),
        ('TANDA', 'TANDA'),
        ('TÉHINI', 'TÉHINI'),
        ('TENGRÉLA', 'TENGRÉLA'),
        ('TIAPOUM', 'TIAPOUM'),
        ('TIASSALÉ', 'TIASSALÉ'),
        ('TIE-N’DIEKRO', 'TIE-N’DIEKRO'),
        ('TIÉBISSOU', 'TIÉBISSOU'),
        ('TIÉMÉ', 'TIÉMÉ'),
        ('TIÉMÉLÉKRO', 'TIÉMÉLÉKRO'),
        ('TIÉNINGBOUÉ', 'TIÉNINGBOUÉ'),
        ('TIENKO', 'TIENKO'),
        ('TIORONIARADOUGOU', 'TIORONIARADOUGOU'),
        ('TORTIYA', 'TORTIYA'),
        ('TOUBA', 'TOUBA'),
        ('TOULÉPLEU', 'TOULÉPLEU'),
        ('TOUMODI', 'TOUMODI'),
        ('TRANSUA', 'TRANSUA'),
        ('TREICHVILLE', 'TREICHVILLE'),
        ('VAVOUA', 'VAVOUA'),
        ('WOROFLA', 'WOROFLA'),
        ('YAKASSÉ-ATTOBROU', 'YAKASSÉ-ATTOBROU'),
        ('YAMOUSSOUKRO', 'YAMOUSSOUKRO'),
        ('YOPOUGON', 'YOPOUGON'),
        ('ZIKISSO', 'ZIKISSO'),
        ('ZOUAN-HOUNIEN', 'ZOUAN-HOUNIEN'),
        ('ZOUKOUGBEU', 'ZOUKOUGBEU'),
        ('ZUÉNOULA', 'ZUÉNOULA'),
        
    ]
    COMMUNES =[
        ('ABENGOUROU', 'ABENGOUROU'),
        ('ABOBO', 'ABOBO'),
        ('ABOISSO', 'ABOISSO'),
        ('ADIAKÉ', 'ADIAKÉ'),
        ('ADJAMÉ', 'ADJAMÉ'),
        ('ADZOPÉ', 'ADZOPÉ'),
        ('AFFÉRY', 'AFFÉRY'),
        ('AGBOVILLE', 'AGBOVILLE'),
        ('AGNIBILÉKROU', 'AGNIBILÉKROU'),
        ('AGOU', 'AGOU'),
        ('AKOUPÉ', 'AKOUPÉ'),
        ('ALÉPÉ', 'ALÉPÉ'),
        ('ANOUMABA', 'ANOUMABA'),
        ('ANYAMA', 'ANYAMA'),
        ('ARRAH', 'ARRAH'),
        ('ASSINIE', 'ASSINIE'),
        ('ASSUÉFFRY', 'ASSUÉFFRY'),
        ('ATTÉCOUBÉ', 'ATTÉCOUBÉ'),
        ('ATTIEGOUAKRO', 'ATTIEGOUAKRO'),
        ('AYAMÉ', 'AYAMÉ'),
        ('AZAGUIÉ', 'AZAGUIÉ'),
        ('BAKO', 'BAKO'),
        ('BANGOLO', 'BANGOLO'),
        ('BASSAWA', 'BASSAWA'),
        ('BÉDIALA', 'BÉDIALA'),
        ('BÉOUMI', 'BÉOUMI'),
        ('BÉTTIÉ', 'BÉTTIÉ'),
        ('BIANKOUMA', 'BIANKOUMA'),
        ('BIN-HOUYÉ', 'BIN-HOUYÉ'),
        ('BINGERVILLE', 'BINGERVILLE'),
        ('BLOLÉQUIN', 'BLOLÉQUIN'),
        ('BOCANDA', 'BOCANDA'),
        ('BODOKRO', 'BODOKRO'),
        ('BONDOUKOU', 'BONDOUKOU'),
        ('BONGOUANOU', 'BONGOUANOU'),
        ('BONIÉRÉDOUGOU', 'BONIÉRÉDOUGOU'),
        ('BONON', 'BONON'),
        ('BONOUA', 'BONOUA'),
        ('BOOKO', 'BOOKO'),
        ('BOROTOU', 'BOROTOU'),
        ('BOTRO', 'BOTRO'),
        ('BOUAFLÉ', 'BOUAFLÉ'),
        ('BOUAKÉ', 'BOUAKÉ'),
        ('BOUNA', 'BOUNA'),
        ('BOUNDIALI', 'BOUNDIALI'),
        ('BROBO', 'BROBO'),
        ('BUYO', 'BUYO'),
        ('COCODY', 'COCODY'),
        ('DABAKALA', 'DABAKALA'),
        ('DABOU', 'DABOU'),
        ('DALOA', 'DALOA'),
        ('DANANÉ', 'DANANÉ'),
        ('DAOUKRO', 'DAOUKRO'),
        ('DIABO', 'DIABO'),
        ('DIANRA', 'DIANRA'),
        ('DIAWALA', 'DIAWALA'),
        ('DIDIÉVI', 'DIDIÉVI'),
        ('DIÉGONÉFLA', 'DIÉGONÉFLA'),
        ('DIKODOUGOU', 'DIKODOUGOU'),
        ('DIMBOKRO', 'DIMBOKRO'),
        ('DIOULATIÉDOUGOU', 'DIOULATIÉDOUGOU'),
        ('DIVO', 'DIVO'),
        ('DJEBONOUA', 'DJEBONOUA'),
        ('DJÈKANOU', 'DJÈKANOU'),
        ('DJIBROSSO', 'DJIBROSSO'),
        ('DOROPO', 'DOROPO'),
        ('DUALLA', 'DUALLA'),
        ('DUÉKOUÉ', 'DUÉKOUÉ'),
        ('ETTROKRO', 'ETTROKRO'),
        ('FACOBLY', 'FACOBLY'),
        ('FERKESSÉDOUGOU', 'FERKESSÉDOUGOU'),
        ('FOUMBOLO', 'FOUMBOLO'),
        ('FRESCO', 'FRESCO'),
        ('FRONAN', 'FRONAN'),
        ('GAGNOA', 'GAGNOA'),
        ('GBELEBAN', 'GBELEBAN'),
        ('GBOGUHÉ', 'GBOGUHÉ'),
        ('GBON', 'GBON'),
        ('GBONNÉ', 'GBONNÉ'),
        ('GOHITAFLA', 'GOHITAFLA'),
        ('GOULIA', 'GOULIA'),
        ('GRABO', 'GRABO'),
        ('GRAND-BASSAM', 'GRAND-BASSAM'),
        ('GRAND-BÉRÉBY', 'GRAND-BÉRÉBY'),
        ('GRAND-LAHOU', 'GRAND-LAHOU'),
        ('GRAND-ZATTRY', 'GRAND-ZATTRY'),
        ('GUÉYO', 'GUÉYO'),
        ('GUIBÉROUA', 'GUIBÉROUA'),
        ('GUIEMBÉ', 'GUIEMBÉ'),
        ('GUIGLO', 'GUIGLO'),
        ('GUINTÉGUÉLA', 'GUINTÉGUÉLA'),
        ('GUITRY', 'GUITRY'),
        ('HIRÉ', 'HIRÉ'),
        ('ISSIA', 'ISSIA'),
        ('JACQUEVILLE', 'JACQUEVILLE'),
        ('KANAKONO', 'KANAKONO'),
        ('KANI', 'KANI'),
        ('KANIASSO', 'KANIASSO'),
        ('KARAKORO', 'KARAKORO'),
        ('KASSÉRÉ', 'KASSÉRÉ'),
        ('KATIOLA', 'KATIOLA'),
        ('KOKOUMBO', 'KOKOUMBO'),
        ('KOLIA', 'KOLIA'),
        ('KOMBORODOUGOU', 'KOMBORODOUGOU'),
        ('KONG', 'KONG'),
        ('KONGASSO', 'KONGASSO'),
        ('KOONAN', 'KOONAN'),
        ('KORHOGO', 'KORHOGO'),
        ('KORO', 'KORO'),
        ('KOUASSI-DATÉKRO', 'KOUASSI-DATÉKRO'),
        ('KOUASSI-KOUASSIKRO', 'KOUASSI-KOUASSIKRO'),
        ('KOUIBLY', 'KOUIBLY'),
        ('KOUMASSI', 'KOUMASSI'),
        ('KOUMBALA', 'KOUMBALA'),
        ('KOUN-FAO', 'KOUN-FAO'),
        ('KOUNAHIRI', 'KOUNAHIRI'),
        ('KOUTO', 'KOUTO'),
        ('LAKOTA', 'LAKOTA'),
        ('LOGOUALÉ', 'LOGOUALÉ'),
        ('M’BAHIAKRO', 'M’BAHIAKRO'),
        ('M’BATTO', 'M’BATTO'),
        ('M’BENGUÉ', 'M’BENGUÉ'),
        ('MADINANI', 'MADINANI'),
        ('MAFÉRÉ', 'MAFÉRÉ'),
        ('MAN', 'MAN'),
        ('MANKONO', 'MANKONO'),
        ('MARCORY', 'MARCORY'),
        ('MASSALA', 'MASSALA'),
        ('MAYO', 'MAYO'),
        ('MÉAGUI', 'MÉAGUI'),
        ('MINIGNAN', 'MINIGNAN'),
        ('MORONDO', 'MORONDO'),
        ('N’DOUCI', 'N’DOUCI'),
        ('NAPIÉ', 'NAPIÉ'),
        ('NASSIAN', 'NASSIAN'),
        ('NIABLÉ', 'NIABLÉ'),
        ('NIAKARAMANDOUGOU', 'NIAKARAMANDOUGOU'),
        ('NIÉLLÉ', 'NIÉLLÉ'),
        ('NIOFOIN', 'NIOFOIN'),
        ('ODIENNÉ', 'ODIENNÉ'),
        ('OUANGOLODOUGOU', 'OUANGOLODOUGOU'),
        ('OUANINOU', 'OUANINOU'),
        ('OUELLÉ', 'OUELLÉ'),
        ('OUMÉ', 'OUMÉ'),
        ('OURAGAHIO', 'OURAGAHIO'),
        ('PLATEAU', 'PLATEAU'),
        ('PORT-BOUËT', 'PORT-BOUËT'),
        ('PRIKRO', 'PRIKRO'),
        ('RUBINO', 'RUBINO'),
        ('SAÏOUA', 'SAÏOUA'),
        ('SAKASSOU', 'SAKASSOU'),
        ('SAMATIGUILA', 'SAMATIGUILA'),
        ('SAN PEDRO', 'SAN PEDRO'),
        ('SANDÉGUÉ', 'SANDÉGUÉ'),
        ('SANGOUINÉ', 'SANGOUINÉ'),
        ('SARHALA', 'SARHALA'),
        ('SASSANDRA', 'SASSANDRA'),
        ('SATAMA-SOKORO', 'SATAMA-SOKORO'),
        ('SATAMA-SOKOURA', 'SATAMA-SOKOURA'),
        ('SÉGUÉLA', 'SÉGUÉLA'),
        ('SÉGUELON', 'SÉGUELON'),
        ('SEYDOUGOU', 'SEYDOUGOU'),
        ('SIFIÉ', 'SIFIÉ'),
        ('SIKENSI', 'SIKENSI'),
        ('SINÉMATIALI', 'SINÉMATIALI'),
        ('SINFRA', 'SINFRA'),
        ('SIPILOU', 'SIPILOU'),
        ('SIRASSO', 'SIRASSO'),
        ('SONGON', 'SONGON'),
        ('SOUBRÉ', 'SOUBRÉ'),
        ('TAABO', 'TAABO'),
        ('TABOU', 'TABOU'),
        ('TAFIRÉ', 'TAFIRÉ'),
        ('TAÏ', 'TAÏ'),
        ('TANDA', 'TANDA'),
        ('TÉHINI', 'TÉHINI'),
        ('TENGRÉLA', 'TENGRÉLA'),
        ('TIAPOUM', 'TIAPOUM'),
        ('TIASSALÉ', 'TIASSALÉ'),
        ('TIE-N’DIEKRO', 'TIE-N’DIEKRO'),
        ('TIÉBISSOU', 'TIÉBISSOU'),
        ('TIÉMÉ', 'TIÉMÉ'),
        ('TIÉMÉLÉKRO', 'TIÉMÉLÉKRO'),
        ('TIÉNINGBOUÉ', 'TIÉNINGBOUÉ'),
        ('TIENKO', 'TIENKO'),
        ('TIORONIARADOUGOU', 'TIORONIARADOUGOU'),
        ('TORTIYA', 'TORTIYA'),
        ('TOUBA', 'TOUBA'),
        ('TOULÉPLEU', 'TOULÉPLEU'),
        ('TOUMODI', 'TOUMODI'),
        ('TRANSUA', 'TRANSUA'),
        ('TREICHVILLE', 'TREICHVILLE'),
        ('VAVOUA', 'VAVOUA'),
        ('WOROFLA', 'WOROFLA'),
        ('YAKASSÉ-ATTOBROU', 'YAKASSÉ-ATTOBROU'),
        ('YAMOUSSOUKRO', 'YAMOUSSOUKRO'),
        ('YOPOUGON', 'YOPOUGON'),
        ('ZIKISSO', 'ZIKISSO'),
        ('ZOUAN-HOUNIEN', 'ZOUAN-HOUNIEN'),
        ('ZOUKOUGBEU', 'ZOUKOUGBEU'),
        ('ZUÉNOULA', 'ZUÉNOULA'),
        
    ]
    phone_regex = RegexValidator(
        regex=r'^\d{2}(\s\d{2}){4}$',
        message="Le numéro doit être au format 05 05 05 05 05"
    )
    idfinvites = models.BigAutoField(primary_key=True)
    eglise = models.ForeignKey(
        'Eglise', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='invites', verbose_name="Église",
    )
    # Pas de "choices" ici volontairement : comme pour Eglise.ville plus haut
    # dans ce fichier, le champ propose une liste de suggestions (recherche +
    # ajout d'une nouvelle valeur) dans le formulaire (InviteForm), au lieu
    # d'un <select> fermé qui empêcherait toute nouvelle nature/nom de
    # programme non prévue à l'avance.
    natureprogramme = models.CharField(max_length=50, verbose_name="Nature du programme",choices=NATURE_PROGRAMME, blank=True, null=True, default=VALEUR_PAR_DEFAUT)
    nom_programme = models.CharField(max_length=100, blank=True, null=True, verbose_name="Nom du programme",choices=NOM_PROGRAMME, default=VALEUR_PAR_DEFAUT)
    date_programme = models.DateField(blank=True, null=True, verbose_name="Date du programme",default=timezone.now)
    programme_accueil = models.ForeignKey(ProgrammeAccueil, on_delete=models.SET_NULL, null=True, blank=True,
                                          related_name='invites', verbose_name="Programme d'accueil")
    nom_inv = models.CharField(max_length=50, verbose_name="Nom")
    prenoms_inv = models.CharField(max_length=80, verbose_name="Prenom")
    date_nais = models.DateField(null=True, blank=True, verbose_name="date de Naissance", default=None)
    age_inv = models.IntegerField(default=0, verbose_name="Âge", blank=True, null=True)
    categorie_inv = models.CharField(max_length=40, choices=[('Aucun', 'Aucun')] + CATEGORIE_INVITE, verbose_name="Adulte/Jeunes", default=VALEUR_PAR_DEFAUT, blank=True)
    telephone_inv = models.CharField(max_length=20, verbose_name="Téléphone", validators=[phone_regex, validate_phone_max_digits])
    nationalite = models.CharField(max_length=50, verbose_name="Nationalité", blank=True, null=True, default=VALEUR_PAR_DEFAUT)
    pays_origine = models.CharField(max_length=50, verbose_name="Pays d'origine", blank=True, null=True, default="CÔTE D'IVOIRE")
    # Pas de "choices" ici non plus : liste de villes de Côte d'Ivoire trop
    #
    ville = models.CharField(max_length=50, verbose_name="Ville d'habitation", blank=True, null=True, default=VALEUR_PAR_DEFAUT)
    communaute_origine = models.CharField(max_length=200, verbose_name="Communauté d'origine", blank=True, null=True, default=VALEUR_PAR_DEFAUT)
    profession_inv = models.CharField(max_length=100,verbose_name="Profession", blank=True, null=True, default=VALEUR_PAR_DEFAUT)
    situation_matri = models.CharField(max_length=40, choices=[('Aucun', 'Aucun')] + SITUATION_MATRIMONIALE, verbose_name="Sit. Matrimoniale", blank=True, null=True, default=VALEUR_PAR_DEFAUT)
    # Idem : la liste des groupes ethniques ne peut pas être figée/exhaustive.
    group_ethni = models.CharField(max_length=50, verbose_name="Groupe Ethnique", blank=True, null=True, default=VALEUR_PAR_DEFAUT)
    group_sang = models.CharField(max_length=5, choices=[('Aucun', 'Aucun')] + GROUPESANGUIN, verbose_name="Groupe Sanguin", default=VALEUR_PAR_DEFAUT, blank=True)
    photo_inv = models.ImageField(upload_to='invites/photos', null=True, blank=True)
    sexe = models.CharField(max_length=15, choices=[('Aucun', 'Aucun')] + sexe, verbose_name="Sexe", default=VALEUR_PAR_DEFAUT, blank=True)
    nom_complet = models.CharField(max_length=200, verbose_name="Nom complet", blank=True, null=True, default=VALEUR_PAR_DEFAUT)
    # Idem : liste de communes trop vaste pour être exhaustive.
    commune_inv = models.CharField(max_length=50, verbose_name="Commune d'habitation", blank=True, null=True, default=VALEUR_PAR_DEFAUT)
    quartier_inv = models.CharField(max_length=50, verbose_name="Quartier", blank=True, null=True, default=VALEUR_PAR_DEFAUT)
    sous_quartier_inv = models.CharField(max_length=50, blank=True, null=True, verbose_name="Sous quartier", default=VALEUR_PAR_DEFAUT)
    point_repere = models.CharField(max_length=50, blank=True, null=True, verbose_name="Point de repère", default=VALEUR_PAR_DEFAUT)
    invite_par = models.CharField(max_length=50, verbose_name="Invité par", blank=True, null=True, default=VALEUR_PAR_DEFAUT)
    telephone_invite_par = models.CharField(max_length=20, verbose_name="Téléphone de l'invitant", validators=[validate_optional_phone, validate_phone_max_digits], null=True, blank=True, default=VALEUR_PAR_DEFAUT)
    motif_inv = models.CharField(max_length=150, blank=True, null=True, verbose_name="Motif de l'invitation", default=VALEUR_PAR_DEFAUT)
    enregistre_par = models.CharField(max_length=25, blank=True, verbose_name="Enregistré par", default=VALEUR_PAR_DEFAUT)
    infos_complementaire = models.CharField(max_length=250, blank=True, null=True, verbose_name="Informations complémentaires", default=VALEUR_PAR_DEFAUT)
    qualite = models.CharField(max_length=50,default="Invité",verbose_name="Qualité", blank=True)
    ouvrier_desuivi = models.CharField(max_length=150, blank=True, null=True, verbose_name="Ouvrier de suivi", default=VALEUR_PAR_DEFAUT)
    num_eglisedemaison = models.CharField(max_length=10, blank=True, null=True, verbose_name="Numéro de l'église de maison", default=VALEUR_PAR_DEFAUT)
    num_appartement = models.CharField(max_length=10, blank=True, null=True, verbose_name="Numéro d'appartement", default=VALEUR_PAR_DEFAUT)
    date_creation = models.DateTimeField(auto_now_add=True, verbose_name="Date création")
    modifle = models.DateTimeField(auto_now=True, verbose_name="Date modification")
    modif_par = models.CharField(max_length=200, verbose_name="Motif", blank=True, null=True, default=VALEUR_PAR_DEFAUT)
    num_registre = models.CharField(max_length=50, verbose_name="Numéro de registre", blank=True, null=True, default=VALEUR_PAR_DEFAUT)
    deja_baptise = models.BooleanField(default=False, verbose_name="Déjà baptisé")
    # vaste pour être exhaustive (voir InviteForm : recherche + ajout libre). Idem : de nouveaux ministères peuvent être créés, la liste ne doit pas
    # être fermée.
    
    class Meta:
        db_table = "INVITES"
        indexes = [
            index_recherche('nom_complet', 'inv_nomcomplet_trgm'),
            index_recherche('nom_inv', 'inv_nom_trgm'),
            index_recherche('prenoms_inv', 'inv_prenoms_trgm'),
            index_recherche('telephone_inv', 'inv_tel_trgm'),
            models.Index(fields=['eglise', 'date_programme'], name='inv_eglise_dateprog_idx'),
        ]
        verbose_name = "Invité"
        verbose_name_plural = "Invités"

    def __str__(self):
        return self.nom_complet or f"{self.nom_inv} {self.prenoms_inv}".strip()

    def save(self, *args, **kwargs):
        is_new = self._state.adding
        # nom_complet est toujours dérivé du nom et des prénoms : sans cela il
        # restait à la valeur par défaut « Aucun » (recherche et rapports faux).
        self.nom_complet = f"{self.nom_inv or ''} {self.prenoms_inv or ''}".strip()
        for field in self._meta.fields:
            if isinstance(field, models.CharField) and field.blank and not getattr(self, field.name):
                setattr(self, field.name, self.VALEUR_PAR_DEFAUT)
        super().save(*args, **kwargs)
        if is_new:
            self.num_registre = f"REG-{self.pk:07d}"
            type(self).objects.filter(pk=self.pk).update(num_registre=self.num_registre)
# =========================  19 classes de gestion des données de l'application AppInvite =========================
#TYPE CHAMPS DE MISSIONS
#========================
class TypeChampsMission(models.Model):
    lib_type_champ = models.CharField(max_length=50, verbose_name="Type de champ")
    ResponsableTypeChamp = models.CharField(max_length=50, verbose_name="Responsable du champ", null=True,blank=True)   
    ContactResponsableTypeChamps = models.CharField(max_length=20, verbose_name="Contact du responsable", validators=[validate_phone_max_digits],null=True,blank=True)
    def __str__(self):
        return self.lib_type_champ

    class Meta:
        db_table = "TYPE_CHAMPS_MISSION"
        verbose_name = "Type de champ de mission"
        verbose_name_plural = "Types de champs de mission"


# =========================
# Champs de mission
# =========================
class ChampsMission(models.Model):
    typedechamp = models.ForeignKey(TypeChampsMission, on_delete=models.CASCADE, verbose_name="1- Type de champ")
    nomduchamp = models.CharField(max_length=80, verbose_name="2- Nom du champ")
    ResponsableChamp = models.CharField(max_length=50, verbose_name="Responsable du champ",blank=True, null=True)
    ContactResponsableChamps = models.CharField(max_length=20, verbose_name="Contact du responsable", validators=[validate_phone_max_digits],blank=True, null=True)

    def __str__(self):
        return f"{self.nomduchamp} ({self.typedechamp})"

    class Meta:
        db_table = "CHAMPS_MISSION"
        verbose_name = "Champ de mission"
        verbose_name_plural = "Champs de mission"
#=========================
#Station champs mission
#========================
class StationChampsMission(models.Model):
    nomchampsmission = models.ForeignKey(ChampsMission, on_delete=models.CASCADE, verbose_name="Champ de mission")
    nom_station = models.CharField(max_length=50, verbose_name="Nom de la station")
    ResponsableStation = models.CharField(max_length=50, verbose_name="Responsable de la station",blank=True, null=True)
    ContactResponsableStation = models.CharField(max_length=20, verbose_name="Contact du responsable", validators=[validate_phone_max_digits],blank=True, null=True)

    def __str__(self):
        return self.nom_station

    class Meta:
        db_table = "STATION_CHAMPS_MISSION"
        verbose_name = "Station de champ de mission"
        verbose_name_plural = "Stations de champs de mission"

#===================================
#Region champs mission
#==================================
class RegionChampsMission(models.Model):
    nom_station = models.ForeignKey(StationChampsMission, on_delete=models.CASCADE, verbose_name="Station de champ de mission")
    nom_region = models.CharField(max_length=50, verbose_name="Nom de la région")
    ResponsableRegion = models.CharField(max_length=50, verbose_name="Responsable de la région",blank=True, null=True)
    ContactResponsableRegion = models.CharField(max_length=20, verbose_name="Contact du responsable", validators=[validate_phone_max_digits],blank=True, null=True)

    def __str__(self):
        return self.nom_region

    class Meta:
        db_table = "REGION_CHAMPS_MISSION"
        verbose_name = "Région champ de mission"
        verbose_name_plural = "Régions champs de mission"

#==========================
#Zone champs mission
#=========================
class ZoneChampsMission(models.Model):
    nom_region = models.ForeignKey(RegionChampsMission, on_delete=models.CASCADE, verbose_name="Région de champ de mission")
    nom_zone = models.CharField(max_length=50, verbose_name="Nom de la zone")
    ResponsableZone = models.CharField(max_length=50, verbose_name="Responsable de la zone",blank=True, null=True)
    ContactResponsableZone = models.CharField(max_length=20, verbose_name="Contact du responsable", validators=[validate_phone_max_digits],blank=True, null=True)
    

    def __str__(self):
        return self.nom_zone

    class Meta:
        db_table = "ZONE_CHAMPS_MISSION"
        verbose_name = "Zone champ de mission"
        verbose_name_plural = "Zones champs de mission"


#=========================
# EGLISE
# =========================
class Eglise(models.Model):
    type_eglise = [
        ('Eglise locale', 'Eglise locale'),
        ('Eglise Externe', 'Eglise Externe'),
        ('Eglise régionale', 'Eglise régionale'),
        ('Eglise annexe', 'Eglise annexe'),
        ('Eglise centrale', 'Eglise centrale'),
        ('Eglise partenaire', 'Eglise partenaire'),
    ]
    
    idfeglise = models.BigAutoField(primary_key=True)
    nom_eglise = models.CharField(max_length=150, verbose_name="Nom de l'église")
    typeEglise = models.CharField(max_length=50, choices=type_eglise, default="Eglise locale", verbose_name="Type d'église")
    ville = models.CharField(max_length=50, verbose_name="Ville/Commune")
    quartier = models.CharField(max_length=50, verbose_name="Quartier")
    sous_quartier = models.CharField(max_length=50, verbose_name="Sous-quartier", null=True, blank=True)
    repere = models.CharField(max_length=50, verbose_name="Repère", null=True, blank=True)
    construite = models.BooleanField(default=False)
    contact = models.CharField(max_length=20, verbose_name="Contact", validators=[validate_phone_max_digits])
    cel_eglise = models.CharField(max_length=20, verbose_name="Téléphone de l'église", validators=[validate_phone_max_digits])
    date_ouverture = models.DateField(verbose_name="Date d'ouverture")
            
    pasteur_actuel = models.ForeignKey(
        'Pasteur',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="eglises_pasteur_actuel",
        db_column="IDfPASTEUR_ACTUEL",
        verbose_name="Pasteur actuel",
    )
    pasteur_second = models.ForeignKey(
        'Pasteur',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="eglises_pasteur_second",
        db_column="IDfPASTEUR_SECOND",
        verbose_name="Pasteur second",
    )
    NomRegion = models.ForeignKey(
        'RegionChampsMission',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="eglises_regionchampsmission",
        db_column="IDfREGIONCHAMPSMISSION",
        verbose_name="Région de champ de mission",
    )
           
    NomZone = models.ForeignKey(
        'ZoneChampsMission',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="eglises_zonechampsmission",
        db_column="IDfZONECHAMPSMISSION",
        verbose_name="Zone de champ de mission",
    )

    
    class Meta:
        db_table = "EGLISE"
        indexes = [
            models.Index(fields=["nom_eglise"]),
            models.Index(fields=["ville"]),
        ]

    def __str__(self):
        return self.nom_eglise

    # ------------------------------------------------------------------
    # Hiérarchie : Eglise -> (Zone) -> Région -> Station -> Champ -> Type
    # La zone est FACULTATIVE : une église peut dépendre directement d'une
    # région. Si une zone est choisie, elle doit appartenir à la région.
    # ------------------------------------------------------------------
    def clean(self):
        super().clean()
        zone = self.NomZone
        if zone is not None:
            if self.NomRegion_id is None:
                self.NomRegion = zone.nom_region
            elif self.NomRegion_id != zone.nom_region_id:
                raise ValidationError({
                    'NomZone': "Cette zone n'appartient pas à la région choisie.",
                })

    def save(self, *args, **kwargs):
       
        if self.NomZone_id and self.NomRegion_id is None:
            self.NomRegion_id = self.NomZone.nom_region_id
            update_fields = kwargs.get('update_fields')
            if update_fields is not None:
                kwargs['update_fields'] = set(update_fields) | {'NomRegion'}
        super().save(*args, **kwargs)

    @property
    def region_liee(self):
        """Région de l'église (directe, sinon celle de sa zone)."""
        if self.NomRegion:
            return self.NomRegion
        return self.NomZone.nom_region if self.NomZone_id else None

    @property
    def station_liee(self):
        region = self.region_liee
        return region.nom_station if region else None

    @property
    def champ_liee(self):
        station = self.station_liee
        return station.nomchampsmission if station else None

    @property
    def type_champ_liee(self):
        champ = self.champ_liee
        return champ.typedechamp if champ else None

    @property
    def chemin_mission(self):
        """Chemin complet remonté : Type > Champ > Station > Région [> Zone]."""
        maillons = [
            self.type_champ_liee and self.type_champ_liee.lib_type_champ,
            self.champ_liee and self.champ_liee.nomduchamp,
            self.station_liee and self.station_liee.nom_station,
            self.region_liee and self.region_liee.nom_region,
            self.NomZone_id and self.NomZone.nom_zone,
        ]
        return ' > '.join(m for m in maillons if m)
    

# =========================
# EGLISES MAISONS
# =========================
class EgliseMaison(models.Model):
    genre = [
        ('HOMME', 'Homme'),
        ('FEMME', 'Femme'),
    ]

    ideglises_maisons = models.BigAutoField(primary_key=True)
    code_cellule = models.CharField(max_length=8,verbose_name="Code cellule",help_text="Code alphanumérique de 8 caractères maximum (ex. CEL0001).", validators=[code_cellule_validator],null=True, blank=True)
    nom_respo = models.CharField(max_length=150, verbose_name="Nom du responsable")
    localite = models.CharField(max_length=50, verbose_name="Localité")
    contact_respo = models.CharField(max_length=20, verbose_name="Contact du responsable", validators=[validate_phone_max_digits])

    eglise = models.ForeignKey(
        Eglise,
        on_delete=models.SET_NULL,
        null=True,
        db_column="IDfEGLISE"
    )
    genre = models.CharField(max_length=50, default="HOMME",choices=genre, verbose_name="Genre")
    effectif = models.IntegerField(default=0, verbose_name="Effectif")
    categorie = models.CharField(max_length=50, default="ADULTE", verbose_name="Catégorie")

    class Meta:
        db_table = "EGLISES_MAISONS"
        indexes = [
            models.Index(fields=["code_cellule"]),
            models.Index(fields=["nom_respo"]),
            models.Index(fields=["localite"]),
        ]

    def __str__(self):
        return self.code_cellule

#****************************************************************
#            DECES   
#****************************************************************    

class Deces(models.Model):
    eglise = models.ForeignKey('Eglise', on_delete=models.SET_NULL, null=True, blank=True, related_name='deces')

    idfdeces = models.BigAutoField(primary_key=True)
    date_deces = models.DateField(verbose_name="Date de décès")
    nom_prenoms = models.CharField(max_length=150, verbose_name="Nom et prénoms")
    sexe = models.CharField(max_length=15, verbose_name="Sexe")
    ministere = models.CharField(max_length=50, verbose_name="Ministère")
    age_dec = models.IntegerField(default=0, verbose_name="Âge")
    cree_le = models.DateTimeField(auto_now_add=True)
    cree_par = models.CharField(max_length=50, verbose_name="Créé par")
    modifle = models.DateTimeField(auto_now=True)
    modif_par = models.CharField(max_length=50, verbose_name="Modifié par")

    class Meta:
        db_table = "DECES"
        verbose_name = "Décès"
        verbose_name_plural = "Décès"

    def __str__(self):
        return f"{self.nom_prenoms} - {self.date_deces}"
    
# =========================
# PASTEUR
# =========================
class Pasteur(models.Model):
    eglise = models.ForeignKey('Eglise', on_delete=models.SET_NULL, null=True, blank=True, related_name='pasteurs')
    sexe = [
        ('Masculin', 'Masculin'),
        ('Féminin', 'Féminin'),
    ]
    titre = [
        ('Docteur', 'Docteur'),
        ('Apotre', 'Apotre'),
        ('Diacre', 'Diacre'),
        ('Evangeliste', 'Evangeliste'),
        ('Pasteur', 'Pasteur'),
        ('Révérend', 'Révérend'),
        ('Révérend Pasteur', 'Révérend Pasteur'),
        ('Révérend Docteur', 'Révérend Docteur'),
        ('Révérend Apotre', 'Révérend Apotre'),
    ]
    fonction = [
        ('Pasteur principal', 'Pasteur principal'),
        ('Pasteur Auxiliaire', 'Pasteur Auxiliaire'),
        ('Missionnaire', 'Missionnaire'),
        ('Etudiant Missionnaire', 'Etudiant Missionnaire'),
        ('Pasteur Missionnaire', 'Pasteur Missionnaire'),
        ('Ministre', 'Ministre'),
    ]
    situationmatri = [
        ('Célibataire', 'Célibataire'),
        ('Marié', 'Marié'),
        ('Divorcé', 'Divorcé'),
        ('Veuf', 'Veuf'),
    ]

    idfpasteur = models.BigAutoField(primary_key=True)
    mle_pst = models.CharField(max_length=6, verbose_name="Matricule", unique=True, help_text="Matricule du pasteur (ex. 0001)")
    titre = models.CharField(max_length=50, choices=titre, verbose_name="Titre", blank=True, null=True,default="non défini")
    fonction = models.CharField(max_length=50, choices=fonction, verbose_name="Fonction", blank=True, null=True)
    nom_pst = models.CharField(max_length=50, verbose_name="Nom")
    prenoms_pst = models.CharField(max_length=75, verbose_name="Prénoms")
    nom_complet = models.CharField(max_length=150, verbose_name="Nom complet")
    sexe = models.CharField(max_length=15,choices=sexe, verbose_name="Sexe", blank=True, null=True)
    cel1 = models.CharField(max_length=20, validators=[validate_phone_max_digits], null=True, blank=True)
    cel2 = models.CharField(max_length=20, validators=[validate_phone_max_digits], null=True, blank=True)
    situationmatri = models.CharField(max_length=50, choices=situationmatri, verbose_name="Situation matrimoniale", blank=True, null=True)
    nom_prenoms_epouse = models.CharField(max_length=50, verbose_name="Nom et prénoms de l'épouse", blank=True, null=True)
    nb_enfants = models.IntegerField(default=0, verbose_name="Nombre d'enfants", blank=True, null=True)
    date_nais = models.DateField(verbose_name="Date de naissance", null=True, blank=True)
    date_bapt = models.DateField(verbose_name="Date de baptême", null=True, blank=True)
    date_prise_fonction = models.DateField(verbose_name="Date de prise de fonction", null=True, blank=True)
    statut = models.CharField(max_length=50, default="En service", verbose_name="Statut", blank=True, null=True)
    date_mariage = models.DateField(verbose_name="Date de mariage", null=True, blank=True)
    promotion = models.CharField(max_length=50, blank=True, null=True)
    photo_pst = models.ImageField(null=True, blank=True, upload_to='pasteurs/photos/', verbose_name="Photo du pasteur")
    photo_epouse = models.ImageField(null=True, blank=True, upload_to='pasteurs/photos/', verbose_name="Photo de l'épouse")
    autre_responsabilite = models.CharField(max_length=50, blank=True, null=True)
    contact_epouse = models.CharField(max_length=20, validators=[validate_phone_max_digits], null=True, blank=True)
    date_creation = models.DateTimeField(null=True, verbose_name="Date de création")
    auteur_crea = models.CharField(max_length=50, verbose_name="Auteur de la création")
    date_modif = models.DateTimeField(null=True, verbose_name="Date de modification")
    auteur_modif = models.CharField(max_length=50, verbose_name="Auteur de la modification")
    est_etabli = models.BooleanField(default=False, verbose_name="Est établi")
    email = models.CharField(max_length=50, verbose_name="Email", blank=True, null=True)
    # Texte calculé automatiquement depuis date_prise_fonction (ex. « 2 ans 9 mois »)
    anciennete = models.CharField(max_length=30, default="0 mois", verbose_name="Ancienneté", blank=True, null=True)
    pays_origine = models.CharField(max_length=50, verbose_name="Pays d'origine", blank=True, null=True)
    agepst = models.IntegerField(default=0, verbose_name="Âge", blank=True, null=True)
    autres_info = models.TextField(verbose_name="Autres informations", blank=True, null=True)
    prem_chp_mis = models.CharField(max_length=50, verbose_name="Premier champ de mission", blank=True, null=True)

    champ_mission = models.ForeignKey(
        'ChampsMission',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='pasteurs',
        verbose_name="Champ de mission affecté",
    )

    class Meta:
        db_table = "PASTEUR"
        indexes = [
            index_recherche('nom_complet', 'pst_nomcomplet_trgm'),
        ]

    def __str__(self):
        return self.nom_complet

    @property
    def anciennete_actuelle(self):
        """Ancienneté « X ans Y mois » toujours à jour : recalculée à partir de
        la date de prise de fonction (la valeur stockée en base date de la dernière
        sauvegarde)."""
        return self.anciennete_texte

    @property
    def anciennete_texte(self):
        """Ancienneté en années et mois (« 2 ans 9 mois »)."""
        from AppInvite.utils import anciennete_texte
        return anciennete_texte(self.date_prise_fonction)

    # ------------------------------------------------------------------
    # Église ACTUELLE du pasteur (fiche du pasteur et son état imprimé)
    # ------------------------------------------------------------------
    @cached_property
    def affectation_actuelle(self):
        """Affectation EN COURS du pasteur : sans date de fin, ou dont la date de fin
        n'est pas encore échue (les affectations créées automatiquement avec une
        église, aux dates vides, sont donc bien « en cours »). S'il y en a plusieurs,
        la plus récemment enregistrée. None si le pasteur n'a aucune affectation en cours."""
        if not self.pk:
            return None
        return (
            Affectation.objects
            .filter(pasteur_id=self.pk, eglise__isnull=False)
            .filter(Q(anneefin__isnull=True) | Q(anneefin__gte=timezone.localdate()))
            .select_related('eglise')
            .order_by('-idaffectation')
            .first()
        )

    @cached_property
    def eglise_actuelle(self):
        """Église où le pasteur est actuellement affecté : celle de son affectation en
        cours ; à défaut, l'église dont il est « pasteur actuel » puis « pasteur second ».
        None si le pasteur n'est affecté à aucune église."""
        affectation = self.affectation_actuelle
        if affectation is not None:
            return affectation.eglise
        if not self.pk:
            return None
        return (
            self.eglises_pasteur_actuel.order_by('-pk').first()
            or self.eglises_pasteur_second.order_by('-pk').first()
        )

    @property
    def rattache_a_une_eglise(self):
        """True si le pasteur est rattaché à une église : affectation en cours, ou
        pasteur actuel / pasteur second d'une église. C'est cette règle qui décide
        du statut « Est établi » (activé automatiquement, jamais saisi à la main)."""
        return self.eglise_actuelle is not None

    @cached_property
    def fonction_eglise_actuelle(self):
        """Fonction exercée dans l'église actuelle (« Pasteur principal », etc.)."""
        affectation = self.affectation_actuelle
        if affectation is not None:
            return affectation.fonction
        eglise = self.eglise_actuelle
        if eglise is None:
            return ''
        return 'Pasteur principal' if eglise.pasteur_actuel_id == self.pk else 'Pasteur auxiliaire'


# =========================
# CHRONO PASTORAL
# =========================
class ChronoPastoral(models.Model):

    eglise = models.ForeignKey(
        Eglise,
        on_delete=models.CASCADE,
        db_column="IDfEGLISE"
    )

    pasteur = models.ForeignKey(
        Pasteur,
        on_delete=models.CASCADE,
        db_column="IDfPASTEUR"
    )

    nom_complet = models.CharField(max_length=150, verbose_name="Nom complet")
    date_arriv = models.DateField(verbose_name="Date d'arrivée")
    date_depart = models.DateField(verbose_name="Date de départ")
    motifs = models.SmallIntegerField(default=0)
    observation = models.CharField(max_length=250, verbose_name="Observation")

    class Meta:
        db_table = "CHRONO_PASTORAL"

    def __str__(self):
        return self.nom_complet

# =========================
# AFFECTATION
# =========================
class Affectation(models.Model):
    fonction_choices = [
        ('Pasteur principal', 'Pasteur principal'),
        ('Pasteur auxiliaire', 'Pasteur auxiliaire'),
        ('Missionnaire', 'Missionnaire'),
        ('Etudiant missionnaire', 'Etudiant missionnaire'),
        ('Pasteur missionnaire', 'Pasteur missionnaire'),
        ('Ministre', 'Ministre'),
    ]
    MINISTERE_choices = [
        ('mceb','MCEB'),
        ('mcid','MCID'),
        ('mcdia','MCDIA'),
        ('mcfa','MCFA'),
        ('mcecf','MCECF'),
        ('mccm','MCCM'),
        ('mcso','MCSO'),
        ('mcrp','MCRP'),
        ('mcEF','MCEF'),
        ('MCLA','MCLA'),
        ('MCDOSH','MCDOSH'),
        ('DCEG','DCEG'),
        ('DECH','DECH'),
        ('DCEP','DCEP'),
        ('DCER','DCER'),
        ('DCEC','DCEC'),
        ('E.M','E.M'),
        ('E.E.J','E.E.J'),
        ('E.A','E.A'),
        ('FNC','Formateur niveau chrétien'),
        ('SP','Secrétariat pastorat'),
        ('MCAP','MCAP'),
        ('SESAP','SESAP')        
    ]

    idaffectation = models.BigAutoField(primary_key=True)
    anneedebut = models.DateField(null=True, blank=True, verbose_name="Année de début")
    anneefin = models.DateField(null=True, blank=True, verbose_name="Année de fin")
    fonction = models.CharField(max_length=50, choices=fonction_choices, verbose_name="Fonction")
    ministere = models.CharField(max_length=50,default='--', choices=MINISTERE_choices, verbose_name="Ministère", blank=True, null=True)
    duree = models.CharField(max_length=60, default="0", verbose_name="Durée", help_text="Durée en années et mois")
    
     
    pasteur = models.ForeignKey(
        'Pasteur',
        on_delete=models.SET_NULL,
        null=True,
        db_column="IDfPASTEUR"
    )
    
    eglise = models.ForeignKey(
        'Eglise',
        on_delete=models.SET_NULL,
        null=True,
        db_column="IDfEGLISE"
    )
    ChampsMission = models.ForeignKey(
        'ChampsMission',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_column="IDfCHAMPSMISSION",
        verbose_name="Champ de mission",
    )

    # Historique pastoral en SAISIE LIBRE (bouton « Ajouter historique Chrono ») : nom et prénom
    # tapés à la main, sans lien vers la table PASTEUR (pasteur reste vide pour ces lignes).
    nom_libre = models.CharField(max_length=100, blank=True, default='', verbose_name="Nom (saisie libre)")
    prenom_libre = models.CharField(max_length=100, blank=True, default='', verbose_name="Prénom (saisie libre)")

    @property
    def est_historique_libre(self):
        return self.pasteur_id is None and bool((self.nom_libre or '').strip())

    @property
    def nom_libre_complet(self):
        return f"{(self.nom_libre or '').strip()} {(self.prenom_libre or '').strip()}".strip()

    @property
    def nom_complet_pasteur(self):
        if self.pasteur:
            return self.pasteur.nom_complet
        return self.nom_libre_complet or "Pasteur inconnu"

    class Meta:
        db_table = "AFFECTATION"

    def __str__(self):
        nom = self.nom_complet_pasteur
        lieu = self.eglise.lieuAffectation if self.eglise else "Lieu inconnu"
        return f"{nom} — {lieu}"
    
# =========================
# PARCOURS MISSIONNAIRE
# =========================
class ParcoursMissionnaire(models.Model):
    eglise = models.ForeignKey('Eglise', on_delete=models.SET_NULL, null=True, blank=True, related_name='parcours_missionnaires')
    MINISTERE = [
        ('mceb','MCEB'),
        ('mcid','MCID'),
        ('mcdia','MCDIA'),
        ('mcfa','MCFA'),
        ('mcecf','MCECF'),
        ('mccm','MCCM'),
        ('mcso','MCSO'),
        ('mcrp','MCRP'),
        ('mcef','MCEF'),
        ('MCLA','MCLA'),
        ('MCDOSH','MCDOSH'),
        ('DCEG','DCEG'),
        ('DECH','DECH'),
        ('DCEP','DCEP'),
        ('DCER','DCER'),
        ('DCEC','DCEC'),
        ('E.M','E.M'),
        ('E.E.J','E.E.J'),
        ('E.A','E.A'),
        ('FNC','Formateur niveau chrétien'),
        ('SP','Secrétariat pastorat'),
        ('MCAP','MCAP'),
        ('SESAP','SESAP')        
    ]

    idparc = models.BigAutoField(primary_key=True)
    eglise_ministere = models.CharField(max_length=50, choices=MINISTERE, verbose_name="Ministère")
    responsabilite = models.CharField(max_length=50, verbose_name="Responsabilité")
    date_debut = models.DateField(verbose_name="Date de début")
    fin_parcours = models.DateField(verbose_name="Date de fin")
    duree = models.IntegerField(default=0, verbose_name="Durée")
    

    pasteur = models.ForeignKey(
        Pasteur,
        on_delete=models.SET_NULL,
        null=True,
        db_column="IDfPASTEUR"
    )

    class Meta:
        db_table = "PARCOURS_MISSIONNAIRE"

    def __str__(self):
        return self.eglise_ministere
# =========================
# DISCIPLINE
# =========================
class Discipline(models.Model):
    eglise = models.ForeignKey('Eglise', on_delete=models.SET_NULL, null=True, blank=True, related_name='disciplines')

    nature = models.CharField(max_length=50, default="SANCTION")
    date_disc = models.DateField()
    nom_prenoms = models.CharField(max_length=150, verbose_name="Nom et prénoms")
    dept = models.CharField(max_length=50, verbose_name="Département")
    motif = models.CharField(max_length=150, verbose_name="Motif")
    age_dec = models.IntegerField(default=0, verbose_name="Âge")
    sexe = models.CharField(max_length=15, verbose_name="Sexe")
    type = models.CharField(max_length=50, default="SANCTION")
    cree_le = models.DateTimeField()
    cree_par = models.CharField(max_length=50,verbose_name="Créé par")
    modifie_le = models.DateTimeField()
    modif_par = models.CharField(max_length=50, verbose_name="Modifié par")
    observation = models.CharField(max_length=250)

    class Meta:
        db_table = "DISCIPLINE"

    def __str__(self):
        return self.nom_prenoms

        
# =========================
# MEMBRES
# =========================
class Membre(models.Model):
    sexe_choices = [
        ('Masculin', 'Masculin'),
        ('Féminin', 'Féminin'),
    ]
    
    situation_matrimoniale_choices = [
        ('enfant', 'enfant'),
        ('Célibataire', 'Célibataire'),
        ('Marié', 'Marié'),
        ('Divorcé', 'Divorcé'),
        ('Veuf', 'Veuf'),
    ]

    nom = models.CharField(max_length=50, verbose_name="Nom", null=True, blank=True)
    prenoms = models.CharField(max_length=150, verbose_name="Prénoms", null=True, blank=True)
    sexe = models.CharField(max_length=15, choices=sexe_choices, verbose_name="Sexe", null=True, blank=True)
    nom_complet = models.CharField(max_length=200, verbose_name="Nom complet", null=True, blank=True)
    date_nais = models.DateField(verbose_name="Date de naissance", null=True, blank=True)
    age = models.IntegerField(default=0, blank=True)
    lieu_naiss = models.CharField(max_length=50, verbose_name="Lieu de naissance", null=True, blank=True)
    groupe_sang = models.CharField(max_length=5, verbose_name="Groupe sanguin", null=True, blank=True)
    group_ethni = models.CharField(max_length=50, verbose_name="Groupe ethnique", null=True, blank=True)
    eglise_locale = models.CharField(max_length=50, verbose_name="Église locale",null=True, blank=True)
    communaute_origine = models.CharField(max_length=50, verbose_name="Communauté d'origine", default="N/C", blank=True)
    date_entree_ministere = models.DateField(verbose_name="Date d'entrée au ministère",null=True, blank=True)
    responsabilite = models.CharField(max_length=50, verbose_name="Responsabilité", default="Ouvrier", blank=True)
    Tel1 = models.CharField(max_length=20, verbose_name="Téléphone 1", null=True, blank=True, validators=[validate_phone_max_digits])
    Tel2 = models.CharField(max_length=20, verbose_name="Téléphone 2", null=True, blank=True, validators=[validate_phone_max_digits])
    profession = models.CharField(max_length=50, verbose_name="Profession", null=True, blank=True)
    situation_matrimoniale = models.CharField(max_length=50,choices=situation_matrimoniale_choices, verbose_name="Situation matrimoniale", blank=True)
    nbre_enfants = models.IntegerField(default=0, verbose_name="Nombre d'enfants", null=True, blank=True)
    baptise = models.BooleanField(default=False, verbose_name="Baptisé")
    date_bapt = models.DateField(verbose_name="Date de baptême",null=True, blank=True)
    eglise_bapt = models.CharField(max_length=50, verbose_name="Église de baptême", null=True, blank=True)
    eglise_origine = models.CharField(max_length=50, verbose_name="Église d'origine", null=True, blank=True)
    email = models.EmailField(verbose_name="Email", null=True, blank=True)
    code_cellule = models.CharField(max_length=30, verbose_name="Code de l'Eglise de maison", null=True, blank=True)
    commune = models.CharField(max_length=50,choices=Invite.COMMUNES, verbose_name="Commune de residence", blank=True)
    quartier = models.CharField(max_length=50, verbose_name="Quartier de residence", null=True, blank=True)
    num_porte = models.CharField(max_length=50, verbose_name="Numéro de porte", null=True, blank=True,default=0)
    historique = models.TextField(null=True, blank=True, verbose_name="Historique")
    autre_infos = models.TextField(null=True, blank=True, verbose_name="Autres informations")
    travailleur = models.BooleanField(default=False)
    whatsapp = models.CharField(max_length=20, null=True, blank=True, validators=[validate_phone_max_digits])
    statut = models.CharField(max_length=50,default="ACTIF", null=True, blank=True)
    date_statut = models.DateField(verbose_name="Date satut", null=True, blank=True)
    personne_a_contacter = models.CharField(max_length=80, verbose_name="Personne à contacter", null=True, blank=True)
    ministere_abrege = models.CharField(max_length=50, verbose_name="Ministère abrégé", null=True, blank=True)
    region_mission = models.CharField(max_length=50, verbose_name="Région spéciale", null=True, blank=True)
    zone = models.CharField(max_length=50, verbose_name="Siège", null=True, blank=True)
    cree_le = models.DateTimeField(auto_now_add=True, verbose_name="Date de création", null=True, blank=True)
    modif_le = models.DateTimeField(auto_now=True, verbose_name="Date de modification", null=True, blank=True)
    creerpar = models.CharField(max_length=50, verbose_name="Créé par",null=True, blank=True)
    modifierpar = models.CharField(max_length=50, verbose_name="Modifié par",null=True, blank=True)
    image_cni = models.ImageField(upload_to='cni/', null=True, blank=True, verbose_name="Image de la CNI")
    photo_membre = models.ImageField(upload_to='photos_membres/', null=True, blank=True, verbose_name="Photo du membre")
     
    eglise = models.ForeignKey(
        'Eglise',
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    eglise_maison = models.ForeignKey(
        'EgliseMaison',
        on_delete=models.SET_NULL,
        null=True, blank=True
    )
    # Fiche invité d'origine quand le membre vient du parcours spirituel
    # (cours terminé) : évite les doublons et permet l'affectation à un ministère.
    invite_source = models.OneToOneField(
        'Invite', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='membre_issu', verbose_name="Invité d'origine",
    )
    class Meta:
        db_table = "MEMBRES"
        indexes = [
            index_recherche('nom_complet', 'mem_nomcomplet_trgm'),
            index_recherche('nom', 'mem_nom_trgm'),
            index_recherche('prenoms', 'mem_prenoms_trgm'),
        ]

    def __str__(self):
        return self.nom_complet
        
# =========================
# Ministere Departement
# =========================
class MinistereDepartement(models.Model):
    eglise = models.ForeignKey('Eglise', on_delete=models.SET_NULL, null=True, blank=True, related_name='ministeres_departements')
    """MINISTERE = [
            ('aucun', 'Aucun'),
            ('mceb','MCEB'),
            ('mcid','MCID'),
            ('mcdia','MCDIA'),
            ('mcfa','MCFA'),
            ('mcecf','MCECF'),
            ('mccm','MCCM'),
            ('mcso','MCSO'),
            ('mcrp','MCRP'),
            ('mcEF','MCEF'),
            ('MCLA','MCLA'),
            ('MCDOSH','MCDOSH'),
            ('DCEG','DCEG'),
            ('DECH','DECH'),
            ('DCEP','DCEP'),
            ('DCER','DCER'),
            ('DCEC','DCEC'),
            ('E.M','E.M'),
            ('E.E.J','E.E.J'),
            ('E.A','E.A'),
            ('FNC','Formateur niveau chrétien'),
            ('SP','Secrétariat pastorat'),
            ('MCAP','MCAP'),
            ('SESAP','SESAP')        
        ]"""
    idministeres_departements = models.BigAutoField(primary_key=True)
    designation_long = models.CharField(max_length=250, verbose_name="Désignation")
    ministere_abrege = models.CharField(max_length=50, verbose_name="Ministère abrégé", default="aucun")
    pasteur = models.ForeignKey(
        'Pasteur',          # Modèle fPASTEUR
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_column="IDfPASTEUR",
        verbose_name="Pasteur responsable"
    )
    class Meta:
        db_table = "MINISTERES_DEPARTEMENTS"

    def __str__(self):
        return f"{self.designation_long} ({self.ministere_abrege})"
# =========================
# Ministere Au Sein Eglise
# =========================
class MinistereAuSeinEglise(models.Model):
    idministere_ausein_eglise = models.BigAutoField(primary_key=True)
    respo_region = models.CharField(max_length=150, verbose_name="Responsable de région")
    contact_regional = models.CharField(max_length=20, verbose_name="Contact régional", validators=[validate_phone_max_digits])
    respo_zone = models.CharField(max_length=150, verbose_name="Responsable de zone")
    contact_zonal = models.CharField(max_length=20, verbose_name="Contact zonal", validators=[validate_phone_max_digits])
    eglise = models.ForeignKey(
        'Eglise',          # Modèle fEGLISE
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_column="IDfEGLISE"
    )
    ministere_departement = models.ForeignKey(
        'MinistereDepartement',  # Modèle fMINISTERES_DEPARTEMENTS
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_column="IDfMINISTERES_DEPARTEMENTS"
    )
    # Pasteur à la tête (qui dirige) du ministère / département
    pasteur_tete = models.ForeignKey(
        'Pasteur',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ministeres_diriges",
        db_column="IDfPASTEUR_TETE",
        verbose_name="Pasteur à la tête du ministère",
    )

    class Meta:
        db_table = "MINISTERE_AUSEIN_EGLISE"

    def __str__(self):
        if self.ministere_departement_id:
            return str(self.ministere_departement)
        return f"Ministère au sein de l'église #{self.pk}"
# =========================
# Visite
# =========================

class Visite(models.Model):
    eglise = models.ForeignKey('Eglise', on_delete=models.SET_NULL, null=True, blank=True, related_name='visites')
    idfvisites = models.BigAutoField(primary_key=True)  # équivalent de SERIAL8 / BIGSERIAL
    date_visite = models.DateField(null=False, blank=False, verbose_name="Date de la visite")
    identite_visiteur = models.CharField(max_length=150, null=False, blank=False, verbose_name="Identité du visiteur")
    respo_visiteur = models.CharField(max_length=50, null=False, blank=False, verbose_name="Responsable du visiteur")
    motif_inv = models.CharField(max_length=150, null=False, blank=False, verbose_name="Motif de l'invitation")
    membres_delegation = models.TextField(null=False, blank=False, verbose_name="Membres de la délégation")
    organisation = models.CharField(max_length=75, null=False, blank=False, verbose_name="Organisation")
    est_responsable_siege = models.BooleanField(default=False, verbose_name="Est responsable du siège")

    if not date_visite:
        date_visite = timezone.now()
    
    class Meta:
        db_table = 'VISITES'  # 
        verbose_name = 'Visite'
        verbose_name_plural = 'Visites'

    def __str__(self):
        return f"{self.identite_visiteur} - {self.date_visite}"
# =========================
# ResponsableDuChamp
# =========================
class ResponsableDuChamp(models.Model):
    eglise = models.ForeignKey('Eglise', on_delete=models.SET_NULL, null=True, blank=True, related_name='responsables_champ')
    idfrespo = models.BigAutoField(primary_key=True)  # équivalent SERIAL8 / BIGSERIAL
    designation = models.CharField(max_length=50, null=False, blank=False, verbose_name="Désignation")
    nom_pasteur = models.CharField(max_length=175, null=False, blank=False, verbose_name="Nom du pasteur")
    contact_pst1 = models.CharField(max_length=20, null=False, blank=False, verbose_name="Contact du pasteur 1", validators=[validate_phone_max_digits])
    contact_pst2 = models.CharField(max_length=20, null=False, blank=False, verbose_name="Contact du pasteur 2", validators=[validate_phone_max_digits])
    email = models.CharField(max_length=256, null=False, blank=False, verbose_name="Email")
    bp = models.CharField(max_length=50, null=False, blank=False, verbose_name="Boîte postale")
    zone_el = models.CharField(max_length=50, null=False, blank=False, verbose_name="Zone éléctoral")
    respo_zone = models.CharField(max_length=150, null=False, blank=False, verbose_name="Responsable de la zone")
    contact_zonal = models.CharField(max_length=20, null=False, blank=False, verbose_name="Contact zonal", validators=[validate_phone_max_digits])
    email_zonal = models.CharField(max_length=50, null=False, blank=False, verbose_name="Email zonal")
    bp_zone = models.CharField(max_length=50, null=False, blank=False, verbose_name="Boîte postale de la zone")
    region_miss = models.CharField(max_length=50, null=False, blank=False, verbose_name="Région mission")
    respo_region = models.CharField(max_length=150, null=False, blank=False, verbose_name="Responsable de la région")
    contact_regional = models.CharField(max_length=20, null=False, blank=False, verbose_name="Contact régional", validators=[validate_phone_max_digits])
    email_region = models.CharField(max_length=50, null=False, blank=False, verbose_name="Email régional")
    bp_region = models.CharField(max_length=50, null=False, blank=False, verbose_name="Boîte postale de la région")

    class Meta:
        db_table = 'RESPONSABLESDUCHAMP'
        verbose_name = 'Responsable du champ'
        verbose_name_plural = 'Responsables du champ'

    def __str__(self):
        return f"{self.designation} - {self.nom_pasteur}"

# =========================
#   Naissance
# =========================
class Naissance(models.Model):
    eglise = models.ForeignKey('Eglise', on_delete=models.SET_NULL, null=True, blank=True, related_name='naissances')
    idfnaissances = models.BigAutoField(primary_key=True)  # équivalent SERIAL8 / BIGSERIAL
    date_nais = models.DateField(null=False, blank=False, verbose_name="Date de naissance")
    date_presentation = models.DateField(null=True, blank=True, verbose_name="Date de présentation de l'enfant")
    sexe = models.CharField(max_length=15, null=False, blank=False, verbose_name="Sexe")
    nom_complet_enf = models.CharField(max_length=200, null=False, blank=False, verbose_name="Nom complet de l'enfant")
    nom_complet_pr = models.CharField(max_length=200, null=False, blank=False, verbose_name="Nom complet du père")
    nom_complet_mr = models.CharField(max_length=200, null=False, blank=False, verbose_name="Nom complet de la mère")
    enregistre_par = models.CharField(max_length=25, null=False, blank=False, verbose_name="Enregistré par")
    cree_le = models.DateTimeField(null=False, blank=False, verbose_name="Créé le")
    modifle = models.DateTimeField(null=False, blank=False, verbose_name="Modifié le")
    modif_par = models.CharField(max_length=50, null=False, blank=False, verbose_name="Modifié par")

    class Meta:
        db_table = 'NAISSANCES'
        verbose_name = 'Naissance'
        verbose_name_plural = 'Naissances'

    def __str__(self):
        return f"{self.nom_complet_enf} ({self.date_nais})"

# =========================
# Mariage
# =========================

class Mariage(models.Model):
    eglise = models.ForeignKey('Eglise', on_delete=models.SET_NULL, null=True, blank=True, related_name='mariages')
    idfmariages = models.BigAutoField(primary_key=True)  # équivalent SERIAL8 / BIGSERIAL
    nom_complet_fr = models.CharField(max_length=150, null=False, blank=False, verbose_name="Nom complet du fiancé")
    eglise_fr = models.CharField(max_length=50, null=False, blank=False, verbose_name="Église du fiancé")
    nom_complet_sr = models.CharField(max_length=150, null=False, blank=False, verbose_name="Nom complet de la fiancée")
    eglise_sr = models.CharField(max_length=50, null=False, blank=False, verbose_name="Église de la fiancée")
    date_mariage = models.DateField(null=False, blank=False, verbose_name="Date de mariage")
    lieu_mar = models.CharField(max_length=50, null=False, blank=False, verbose_name="Lieu du mariage")
    beni_par = models.CharField(max_length=50, null=False, blank=False, verbose_name="Bénit par")
    observation = models.CharField(max_length=250, null=False, blank=False, verbose_name="Observation")
    cree_le = models.DateTimeField(null=False, blank=False, verbose_name="Créé le")
    cree_par = models.CharField(max_length=50, null=False, blank=False, verbose_name="Créé par")
    modifle = models.DateTimeField(null=False, blank=False, verbose_name="Modifié le")
    modif_par = models.CharField(max_length=50, null=False, blank=False, verbose_name="Modifié par")

    class Meta:
        db_table = 'MARIAGES'
        verbose_name = 'Mariage'
        verbose_name_plural = 'Mariages'

    def __str__(self):
        return f"{self.nom_complet_fr} & {self.nom_complet_sr} ({self.date_mariage})"
    
# =========================
#   Enfant Protégé
# =========================
class EnfantProtege(models.Model):
    eglise = models.ForeignKey('Eglise', on_delete=models.SET_NULL, null=True, blank=True, related_name='enfants_proteges')
    sexe = [
        ('Masculin', 'Masculin'),
        ('Féminin', 'Féminin'),
    ]
    
    idfenf_prot = models.BigAutoField(primary_key=True) 
    nom_prenoms_enfadop = models.CharField(max_length=150, null=False, blank=False, verbose_name="Nom et prénoms de l'enfant protégé")
    sexe = models.CharField(max_length=15, null=False, choices=sexe, blank=False, verbose_name="Sexe")
    date_nais = models.DateField(null=False, blank=False, verbose_name="Date de naissance")
    age_enftleg = models.IntegerField(default=0, null=False, blank=False, verbose_name="Âge de l'enfant")
    profession_enf = models.CharField(max_length=50, null=False, blank=False, verbose_name="Profession de l'enfant")
    vit_aveclafamille = models.BooleanField(default=False, verbose_name="Vit avec la famille")
    pasteur = models.ForeignKey(
        Pasteur,
        on_delete=models.SET_NULL, 
        null=True,
        blank=True,
        db_column="IDfPASTEUR",
        verbose_name="Enfant du Pasteur"
    )

    class Meta:
        db_table = 'ENFANTS_PROTEGES'
        verbose_name = 'Enfant Protégé'
        verbose_name_plural = 'Enfants Protégés'

    def __str__(self):
        return f"{self.nom_prenoms_enfadop} ({self.sexe})"

# =========================
#   Enfant Legitime
# =========================

class EnfantLegitime(models.Model):
    eglise = models.ForeignKey('Eglise', on_delete=models.SET_NULL, null=True, blank=True, related_name='enfants_legitimes')
    sexe = [
        ('Masculin', 'Masculin'),
        ('Féminin', 'Féminin'),
    ]    
        
    idfenf_leg = models.BigAutoField(primary_key=True)  # équivalent SERIAL8 / BIGSERIAL
    nom_prenoms_enfleg = models.CharField(max_length=150, null=False, blank=False, verbose_name="Nom et prénoms de l'enfant légitime")
    sexe = models.CharField(max_length=15, choices=sexe, null=False, blank=False, verbose_name="Sexe")
    date_nais = models.DateField(null=False, blank=False, verbose_name="Date de naissance")
    age_enftleg = models.IntegerField(default=0, null=False, blank=False, verbose_name="Âge de l'enfant")
    profession_enf = models.CharField(max_length=50, null=False, blank=False, verbose_name="Profession de l'enfant")
    vit_aveclafamille = models.BooleanField(default=False, verbose_name="Vit avec la famille")
    pasteur = models.ForeignKey(
        Pasteur,
        on_delete=models.SET_NULL, 
        null=True,
        blank=True,
        db_column="IDfPASTEUR",
        verbose_name="Enfant du Pasteur"
    )

    class Meta:
        db_table = 'ENFANTS_LEGITIMES'
        verbose_name = 'Enfant Légitime'
        verbose_name_plural = 'Enfants Légitimes'

    def __str__(self):
        return f"{self.nom_prenoms_enfleg} ({self.sexe})"

# =========================
# ENFANTS ADOPTIFS
# =========================
class EnfantAdoptif(models.Model):
    eglise = models.ForeignKey('Eglise', on_delete=models.SET_NULL, null=True, blank=True, related_name='enfants_adoptifs')
    sexe = [
        ('Masculin', 'Masculin'),
        ('Féminin', 'Féminin'),
    ]
    nom_prenoms = models.CharField(max_length=150, verbose_name="Nom et prénoms")
    sexe = models.CharField(max_length=15,choices=sexe, verbose_name="Sexe")
    date_nais = models.DateField(verbose_name="Date de naissance")
    age = models.IntegerField(default=0, verbose_name="Âge")
    profession = models.CharField(max_length=50, verbose_name="Profession")
    vit_avec_famille = models.BooleanField(default=False, verbose_name="Vit avec la famille")
    pasteur = models.ForeignKey(
        Pasteur,
        on_delete=models.SET_NULL,
        null=True,
        db_column="IDfPASTEUR",
        verbose_name="Enfant du Pasteur"
    )

    class Meta:
        db_table = "ENFANTS_ADOPTIFS"


# =========================================================================
# « EST ÉTABLI » (pasteur) : automatique, selon le rattachement à une église
# =========================================================================
def synchroniser_est_etabli(pasteur_ids):
    """Met à jour la colonne `est_etabli` des pasteurs indiqués : activée dès que le
    pasteur est rattaché à une église (affectation en cours, ou pasteur actuel /
    second d'une église), désactivée sinon. Utilise `update()` : aucune autre
    colonne (photos comprises) n'est touchée et aucun signal pre_save n'est déclenché.
    Retourne le nombre de pasteurs dont la valeur a changé."""
    ids = {pk for pk in pasteur_ids if pk}
    modifies = 0
    for pasteur in Pasteur.objects.filter(pk__in=ids):
        etabli = pasteur.rattache_a_une_eglise
        if pasteur.est_etabli != etabli:
            Pasteur.objects.filter(pk=pasteur.pk).update(est_etabli=etabli)
            modifies += 1
    return modifies


@receiver(pre_save, sender=Affectation)
def _affectation_memoriser_ancien_pasteur(sender, instance, raw=False, **kwargs):
    if raw or not instance.pk:
        instance._ancien_pasteur_id = None
        return
    instance._ancien_pasteur_id = (
        Affectation.objects.filter(pk=instance.pk).values_list('pasteur_id', flat=True).first()
    )


@receiver(post_save, sender=Affectation)
def _affectation_synchroniser_est_etabli(sender, instance, raw=False, **kwargs):
    if raw:
        return
    synchroniser_est_etabli([instance.pasteur_id, getattr(instance, '_ancien_pasteur_id', None)])


@receiver(post_delete, sender=Affectation)
def _affectation_supprimee_synchroniser_est_etabli(sender, instance, **kwargs):
    synchroniser_est_etabli([instance.pasteur_id])


@receiver(pre_save, sender=Eglise)
def _eglise_memoriser_anciens_pasteurs(sender, instance, raw=False, **kwargs):
    if raw or not instance.pk:
        instance._anciens_pasteurs_ids = []
        return
    anciens = Eglise.objects.filter(pk=instance.pk).values_list(
        'pasteur_actuel_id', 'pasteur_second_id').first()
    instance._anciens_pasteurs_ids = list(anciens or [])


@receiver(post_save, sender=Eglise)
def _eglise_synchroniser_est_etabli(sender, instance, raw=False, **kwargs):
    if raw:
        return
    synchroniser_est_etabli(
        [instance.pasteur_actuel_id, instance.pasteur_second_id]
        + list(getattr(instance, '_anciens_pasteurs_ids', []))
    )


@receiver(post_delete, sender=Eglise)
def _eglise_supprimee_synchroniser_est_etabli(sender, instance, **kwargs):
    synchroniser_est_etabli([instance.pasteur_actuel_id, instance.pasteur_second_id])


# =========================================================================
# PROFIL UTILISATEUR (extension du modèle User de Django)
# =========================================================================
# On ne peut pas ajouter directement de champ au modèle auth.User sans
# changer AUTH_USER_MODEL 
from django.conf import settings


class Profil(models.Model):
    # --- Profils (rôles) de l'application -------------------------------
    # Profils rattachés à UNE église :
    #   ADMIN_EGLISE          : tous les droits sur son église + création de tous les comptes de son église
    #   UTILISATEUR           : accès complet ; choisit l'église active dans l'application
    #   OPERATEUR_MOBILE      : saisie des invités uniquement (interface mobile)
    #   OPERATEUR_EGLISE      : saisie dans l'application selon les autorisations données par l'Admin_Eglise
    #   UTILISATEUR_MINISTERE : enregistre / modifie / voit les membres de SON ministère uniquement
    #   UTILISATEUR_EGLISE    : lecture seule de toutes les listes de son église (export Excel + impression)
    #   UTILISATEUR_FINANCIER : saisit uniquement les opérations financières de son église
    # Profil global (toutes les églises) :
    #   ADMIN_FINANCIER       : consolidation financière de toutes les églises (filtres, impression)
    ROLE_UTILISATEUR_EGLISE = 'UTILISATEUR_EGLISE'
    ROLE_UTILISATEUR = 'UTILISATEUR'  # Accès complet ; choisit l'église active dans l'application.
    ROLE_OPERATEUR_MOBILE = 'OPERATEUR_MOBILE'
    ROLE_OPERATEUR_EGLISE = 'OPERATEUR_EGLISE'
    ROLE_ADMIN_EGLISE = 'ADMIN_EGLISE'
    ROLE_UTILISATEUR_MINISTERE = 'UTILISATEUR_MINISTERE'
    ROLE_UTILISATEUR_FINANCIER = 'UTILISATEUR_FINANCIER'
    ROLE_ADMIN_FINANCIER = 'ADMIN_FINANCIER'
    ROLE_FORMATEUR_NC = 'FORMATEUR NC'
    ROLE_GESTIONNAIRE_PATRIMOINE = 'GESTIONNAIRE PATRIMOINE'
    ROLE_DIACONAT = 'DIACONAT'
    ROLE_PASTEUR = 'PASTEUR'
    ROLES = [
        (ROLE_ADMIN_EGLISE, 'Admin église'),
        (ROLE_OPERATEUR_MOBILE, 'Opérateur mobile'),
        (ROLE_OPERATEUR_EGLISE, 'Opérateur église'),
        (ROLE_UTILISATEUR_MINISTERE, 'Utilisateur ministère'),
        (ROLE_UTILISATEUR_EGLISE, 'Utilisateur église'),
        (ROLE_UTILISATEUR_FINANCIER, 'Utilisateur financier'),
        (ROLE_ADMIN_FINANCIER, 'Admin financier (toutes les églises)'),
        (ROLE_UTILISATEUR, 'Utilisateur (tous droits)'),
        (ROLE_FORMATEUR_NC, 'Formateur nouveau chrétien'),
        (ROLE_GESTIONNAIRE_PATRIMOINE, 'Gestionnaire patrimoine'),
        (ROLE_DIACONAT, 'Diaconat'),
        (ROLE_PASTEUR, 'Pasteur'),
    ]
   
    ROLES_CREABLES_PAR_ADMIN_EGLISE = [
        (code, libelle) for code, libelle in ROLES
        
        if code not in ('ADMIN_FINANCIER', 'UTILISATEUR')
    ]
    # Rôles qui ne se rattachent à aucune église précise.
    ROLES_GLOBAUX = (ROLE_ADMIN_FINANCIER,ROLE_UTILISATEUR)
    ROLES_ACCES_COMPLET = ('ADMIN_EGLISE', 'UTILISATEUR')
    ROLES_GESTIONNAIRES_COMPTES = ('ADMIN_EGLISE', 'UTILISATEUR')
    ROLES_PARAMETRABLES = [
        (code, libelle) for code, libelle in ROLES
        if code not in ('ADMIN_EGLISE', 'UTILISATEUR', 'OPERATEUR_MOBILE')
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profil',
    )
    role = models.CharField(
        max_length=30,
        choices=ROLES,
        default=ROLE_UTILISATEUR_EGLISE,
    )
    ministere = models.ForeignKey(
        'MinistereDepartement', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='profils', verbose_name="Ministère de rattachement",
        help_text="Obligatoire pour le profil « Utilisateur ministère » : il ne voit que les membres de ce ministère.",
    )
    eglise = models.ForeignKey(
        'Eglise', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='profils', verbose_name="Église de rattachement",
    )
    nom_complet = models.CharField(
        max_length=150,
        verbose_name="Nom complet",
        blank=True,
        help_text="Nom affiché comme auteur des enregistrements (ex. dans « Enregistré par »).",
    )
    mot_de_passe_a_changer = models.BooleanField(
        default=False,
        verbose_name="Mot de passe à changer à la prochaine connexion",
    )

    class Meta:
        verbose_name = "Profil utilisateur"
        verbose_name_plural = "Profils utilisateurs"

    def __str__(self):
        return self.nom_complet or self.user.get_username()

    @property
    def acces_complet(self):
        """Admin église et Utilisateur : tous les droits sur tous les sous-menus."""
        return self.role in self.ROLES_ACCES_COMPLET

    @property
    def peut_gerer_comptes(self):
        """Créer / modifier les comptes et leur attribuer un profil."""
        return self.role in self.ROLES_GESTIONNAIRES_COMPTES

    def sous_menus_autorises(self, action='lire'):
        """Sous-menus actifs pour lesquels le PROFIL (rôle) a le droit `action`
        (lire, creer, modifier ou supprimer)."""
        if action not in ACTIONS_CRUD:
            action = 'lire'
        if self.role == self.ROLE_OPERATEUR_MOBILE:
            return SousMenu.objects.none()
        sous_menus = SousMenu.objects.filter(actif=True)
        if self.acces_complet:
            return sous_menus.order_by('ordre')
        return sous_menus.filter(
            autorisations_role__role=self.role,
            **{f'autorisations_role__peut_{action}': True},
        ).order_by('ordre')

    def menus_autorises(self, action='lire'):
        sous_menus = self.sous_menus_autorises(action=action)
        if not sous_menus.exists():
            return Menus.objects.none()
        return Menus.objects.filter(
            actif=True,
            sous_menus__in=sous_menus,
        ).distinct().order_by('ordre')

    def nom_affichage(self):
        """Nom à utiliser pour tracer qui a saisi/modifié une donnée :
        le nom complet du profil s'il est renseigné, sinon le nom complet
        Django (first_name + last_name), sinon le nom d'utilisateur."""
        return self.nom_complet or self.user.get_full_name() or self.user.get_username()


class AutorisationRole(models.Model):
  
    
    role = models.CharField(max_length=30, choices=Profil.ROLES, db_index=True)
    eglise = models.ForeignKey(
        'Eglise', on_delete=models.CASCADE, null=True, blank=True,
        related_name='autorisations_roles',
        help_text="Vide pour les droits globaux ; renseigné pour une personnalisation d'église.",
    )
    sous_menu = models.ForeignKey(
        SousMenu, on_delete=models.CASCADE, related_name='autorisations_role'
    )
    peut_lire = models.BooleanField(default=False, verbose_name='Lire')
    peut_creer = models.BooleanField(default=False, verbose_name='Créer')
    peut_modifier = models.BooleanField(default=False, verbose_name='Modifier')
    peut_supprimer = models.BooleanField(default=False, verbose_name='Supprimer')

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['role', 'sous_menu'],
                condition=Q(eglise__isnull=True),
                name='unique_ar_role_sm_global',
            ),
            models.UniqueConstraint(
                fields=['role', 'sous_menu', 'eglise'],
                condition=Q(eglise__isnull=False),
                name='unique_ar_role_sm_eglise',
            ),
        ]
        verbose_name = 'Autorisation de profil'
        verbose_name_plural = 'Droits par profil'

    def __str__(self):
        return f'{self.get_role_display()} -> {self.sous_menu.nom}'


# =====================================================================
#  PARCOURS SPIRITUEL DE L'INVITÉ :
#  Invité -> Cours de baptême -> Baptisé -> Discipolat -> Membre
#
#  CoursBapteme, Baptise et Discipolat héritent (héritage Django
#  multi-tables) 
# =====================================================================

class SessionParcours(models.Model):
    """Le « PÈRE » (comme l'en-tête d'une facture) : un cours de baptême ou de
    discipolat avec son libellé, ses dates, son pasteur de département, son
    responsable et son statut. Les invités inscrits en sont les « FILS » (comme
    les lignes de détail d'une facture)."""

    STATUT_CHOICES = [
        ('PLANIFIE', 'Planifié'),
        ('EN_COURS', 'En cours'),
        ('TERMINE', 'Terminé'),
        ('ANNULE', 'Annulé'),
    ]

    idsession = models.BigAutoField(primary_key=True)
    eglise = models.ForeignKey(
        'Eglise', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='sessions_%(class)s',
    )
    libelle = models.CharField(max_length=150, verbose_name="Libellé")
    date_debut = models.DateField(verbose_name="Date de début")
    date_fin = models.DateField(verbose_name="Date de fin")
    pasteur_departement = models.CharField(max_length=150, verbose_name="Pasteur du département")
    responsable_cours = models.CharField(max_length=150, verbose_name="Responsable du cours")
    statut = models.CharField(max_length=20, choices=STATUT_CHOICES, default='PLANIFIE', verbose_name="Statut")

    # Traçabilité (remplie automatiquement, jamais saisie)
    cree_par = models.CharField(max_length=100, blank=True, default='', verbose_name="Créé par")
    cree_le = models.DateTimeField(null=True, blank=True, verbose_name="Créé le")
    modif_par = models.CharField(max_length=100, blank=True, default='', verbose_name="Modifié par")
    modifie_le = models.DateTimeField(null=True, blank=True, verbose_name="Modifié le")

    class Meta:
        abstract = True

    def __str__(self):
        return self.libelle


class SessionCoursBapteme(SessionParcours):
    """Cours de baptême (père). Ses inscrits : CoursBapteme.session_cours."""

    class Meta:
        db_table = "SESSIONS_COURS_BAPTEME"
        verbose_name = "Cours de baptême"
        verbose_name_plural = "Cours de baptême"


class SessionBapteme(SessionParcours):
    """Baptême (père) : une cérémonie de baptême avec son libellé, ses dates,
    son pasteur, son responsable et son statut. Les invités inscrits au cours
    de baptême qui y sont baptisés en sont les « FILS » : Baptise.session_bapteme.
    Enregistrer un baptisé l'inscrit automatiquement au cours de discipolat."""

    lieu_bapteme = models.CharField(
        max_length=150, blank=True, null=True, default="Aucun", verbose_name="Lieu du baptême",
    )
    officiant = models.CharField(
        max_length=150, blank=True, null=True, default="Aucun", verbose_name="Officiant (pasteur)",
    )
    # La promotion est SAISIE ICI (au baptême) ; le discipolat l'affiche, il ne la saisit plus.
    promotion = models.CharField(
        max_length=100, blank=True, null=True, default="Aucun", verbose_name="Promotion",
    )

    class Meta:
        db_table = "SESSIONS_BAPTEME"
        verbose_name = "Baptême"
        verbose_name_plural = "Baptêmes"


class SessionDiscipolat(SessionParcours):
    """Cours de discipolat (père). Ses inscrits : Discipolat.session_discipolat."""

    promotion = models.CharField(
        max_length=100, blank=True, null=True, default="Aucun", verbose_name="Promotion",
    )

    @property
    def promotion_affichee(self):
        """Promotion venant du BAPTÊME des inscrits de ce cours (plusieurs promotions possibles,
        séparées par « / »). À défaut, l'ancienne valeur saisie à la main (données historiques)."""
        promos = (
            SessionBapteme.objects.filter(inscrits__discipolats__session_discipolat=self)
            .exclude(promotion__isnull=True).exclude(promotion__in=['', 'Aucun'])
            .values_list('promotion', flat=True).distinct().order_by('promotion')
        )
        promos = list(promos)
        if promos:
            return ' / '.join(promos)
        return self.promotion if self.promotion and self.promotion != 'Aucun' else 'Aucun'

    class Meta:
        db_table = "SESSIONS_DISCIPOLAT"
        verbose_name = "Cours de discipolat"
        verbose_name_plural = "Cours de discipolat"


class CoursBapteme(Invite):
    """Étape 1 : l'invité s'inscrit au cours de baptême.
    Comme Baptise et Discipolat, cette classe hérite de toutes les
    propriétés de Invite via l'héritage multi-tables de Django : le champ
    `invite` ci-dessous est la clé primaire de CoursBapteme et, en même
    temps, la clé étrangère (obligatoire) vers Invite (`invite_id`)."""

    STATUT_CHOICES = [
        ('EN_COURS', 'En cours'),
        ('TERMINE', 'Terminé'),
        ('ABANDONNE', 'Abandonné'),
    ]

    invite = models.OneToOneField(
        Invite, on_delete=models.CASCADE, parent_link=True,
        primary_key=True, related_name='dossier_cours_bapteme',
    )
    
    # Le « père » : le cours de baptême auquel l'invité est inscrit (ligne de détail)
    session_cours = models.ForeignKey(
        SessionCoursBapteme, on_delete=models.PROTECT, null=True, blank=True,
        related_name='inscrits', verbose_name="Cours de baptême",
    )
    date_inscription = models.DateField(
        default=timezone.now, verbose_name="Date d'inscription au cours de baptême",
    )
    session = models.CharField(
        max_length=100, blank=True, null=True, default="Aucun",
        verbose_name="Session / Promotion",
    )
    formateur = models.CharField(
        max_length=100, blank=True, null=True, default="Aucun", verbose_name="Formateur",
    )
    statut = models.CharField(
        max_length=20, choices=STATUT_CHOICES, default='EN_COURS', verbose_name="Statut du cours",
    )
    observation = models.CharField(max_length=250, blank=True, null=True, default="Aucun")

    class Meta:
        db_table = "COURS_BAPTEME"
        verbose_name = "Cours de baptême"
        verbose_name_plural = "Cours de baptême"

    def __str__(self):
        return f"{self.nom_complet} - Cours de baptême"


class Baptise(Invite):
    """Étape 2 : l'invité, obligatoirement déjà inscrit au cours de baptême
    (CoursBapteme), est baptisé."""

    invite = models.OneToOneField(
        Invite, on_delete=models.CASCADE, parent_link=True,
        primary_key=True, related_name='dossier_baptise',
    )
    cours_bapteme = models.ForeignKey(
        CoursBapteme, on_delete=models.PROTECT,
        related_name='baptises', verbose_name="Cours de baptême suivi (obligatoire)",
    )

    # Le « père » : le baptême (cérémonie) auquel ce baptisé appartient (ligne de détail)
    session_bapteme = models.ForeignKey(
        SessionBapteme, on_delete=models.PROTECT, null=True, blank=True,
        related_name='inscrits', verbose_name="Baptême",
    )

    date_bapteme = models.DateField(
        default=timezone.localdate, verbose_name="Date du jour de baptême", blank=True, null=True,
        help_text="Jour où le nouveau a été baptisé : cette date est reprise à l'identique dans sa fiche membre.",
    )
    lieu_bapteme = models.CharField( max_length=150, blank=True, null=True, default="Aucun", verbose_name="Lieu du baptême",)
    officiant = models.CharField(
        max_length=150, blank=True, null=True, default="Aucun",
        verbose_name="Officiant (pasteur)",
    )
    numero_certificat = models.CharField(
        max_length=50, blank=True, null=True, default="Aucun",
        verbose_name="N° certificat de baptême",
    )
    # Étape 3 (voir mise à jour du cahier des charges) : affecter le baptisé
    # à un ministère l'enregistre directement dans la table des membres
    # (voir le signal creer_membre_apres_affectation_ministere ci-dessous).
    ministere_affecte = models.ForeignKey(
        'MinistereAuSeinEglise', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='baptises_affectes', verbose_name="Ministère d'affectation",
    )
    date_affectation_ministere = models.DateField(
        null=True, blank=True, verbose_name="Date d'affectation au ministère",
    )
    membre = models.OneToOneField(
        'Membre', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='baptise_origine', verbose_name="Fiche membre générée",
    )

    class Meta:
        db_table = "BAPTISES"
        verbose_name = "Baptisé"
        verbose_name_plural = "Baptisés"

    def __str__(self):
        return f"{self.nom_complet} - Baptisé le {self.date_bapteme}"
    
    pass


class Discipolat(Invite):
    """Étape intermédiaire : le baptisé (obligatoirement déjà enregistré
    dans Baptise) suit les cours de discipolat avant d'être déclaré membre
    (formation complémentaire, indépendante de la création effective de la
    fiche Membre qui, elle, est déclenchée par l'affectation à un ministère
    - voir Baptise.ministere_affecte)."""

    STATUT_CHOICES = [
        ('EN_COURS', 'En cours'),
        ('TERMINE', 'Terminé'),
        ('ABANDONNE', 'Abandonné'),
    ]

    invite = models.OneToOneField(
        Invite, on_delete=models.CASCADE, parent_link=True,
        primary_key=True, related_name='dossier_discipolat',
    )
    baptise = models.ForeignKey(
        Baptise, on_delete=models.PROTECT, null=False, blank=False,
        related_name='discipolats', verbose_name="Baptisé concerné (obligatoire)",
    )
    # Le « père » : le cours de discipolat auquel le baptisé est inscrit (ligne de détail)
    session_discipolat = models.ForeignKey(
        SessionDiscipolat, on_delete=models.PROTECT, null=True, blank=True,
        related_name='inscrits', verbose_name="Cours de discipolat",
    )
    date_inscription = models.DateField(
        default=timezone.now, verbose_name="Date d'inscription en discipolat",
    )
    niveau = models.CharField(
        max_length=100, blank=True, null=True, default="Aucun", verbose_name="Niveau / Module",
    )
    formateur = models.CharField(
        max_length=100, blank=True, null=True, default="Aucun", verbose_name="Formateur",
    )
    statut = models.CharField(
        max_length=20, choices=STATUT_CHOICES, default='EN_COURS', verbose_name="Statut",
    )
    declare_membre = models.BooleanField(default=False, verbose_name="Déclaré membre")
    date_declaration_membre = models.DateField(
        null=True, blank=True, verbose_name="Date de déclaration comme membre",
    )

    class Meta:
        db_table = "DISCIPOLATS"
        verbose_name = "Discipolat"
        verbose_name_plural = "Discipolats"

    def __str__(self):
        return f"{self.nom_complet} - Discipolat"


class MembreMinistere(models.Model):
    """Historique des affectations d'un membre à un ministère. L'affectation
    en cours est celle dont `date_fin` est vide : le membre fait partie de ce
    ministère jusqu'à sa prochaine affectation vers un autre ministère."""

    membre = models.ForeignKey(Membre, on_delete=models.CASCADE, related_name='affectations_ministere')
    ministere = models.ForeignKey(
        'MinistereDepartement', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='affectations_membres', verbose_name="Ministère",
    )
    ministere_libelle = models.CharField(max_length=300, verbose_name="Ministère (libellé)")
    ministere_abrege = models.CharField(max_length=50, blank=True, default='')
    date_debut = models.DateField(default=timezone.now, verbose_name="Date d'affectation")
    date_fin = models.DateField(null=True, blank=True, verbose_name="Fin d'affectation")
    eglise = models.ForeignKey('Eglise', on_delete=models.SET_NULL, null=True, blank=True)
    enregistre_par = models.CharField(max_length=100, blank=True, default='')
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "MEMBRES_MINISTERES"
        verbose_name = "Affectation de membre à un ministère"
        verbose_name_plural = "Affectations de membres aux ministères"
        ordering = ['-date_debut', '-id']

    def __str__(self):
        return f"{self.membre} → {self.ministere_libelle}"


def creer_membre_depuis_invite(invite, ministere_abrege=None, date_entree=None, auteur="Système (parcours)"):
    """Retourne (membre, cree). Crée la fiche Membre d'un invité du parcours
    (cours terminé ou affectation de baptisé) si elle n'existe pas encore ;
    sinon retourne la fiche existante (pas de doublon)."""
    existant = Membre.objects.filter(invite_source_id=invite.pk).first()
    if existant is not None:
        baptise_existant = Baptise.objects.filter(pk=invite.pk).first()
        if baptise_existant is not None:
            synchroniser_date_bapteme(baptise_existant)
            existant.refresh_from_db(fields=['baptise', 'date_bapt'])
        return existant, False
    baptise = Baptise.objects.filter(pk=invite.pk).first()
    sexe_membre = {'M': 'Masculin', 'F': 'Féminin'}.get(invite.sexe)
    situation_membre = {
        'CELIBATAIRE': 'Célibataire', 'MARIE': 'Marié', 'DIVORCE': 'Divorcé',
        'VEUF': 'Veuf', 'ENFANT': 'enfant',
    }.get(invite.situation_matri, 'Célibataire')
    aujourd_hui = timezone.now().date()
    membre = Membre.objects.create(
        nom=invite.nom_inv,
        prenoms=invite.prenoms_inv,
        sexe=sexe_membre,
        nom_complet=invite.nom_complet,
        date_nais=invite.date_nais,
        age=invite.age_inv or 0,
        group_ethni=invite.group_ethni,
        groupe_sang=invite.group_sang,
        eglise_locale=invite.eglise.nom_eglise if invite.eglise_id else "Aucun",
        communaute_origine=invite.communaute_origine or "N/C",
        date_entree_ministere=date_entree or aujourd_hui,
        responsabilite="Ouvrier",
        Tel1=invite.telephone_inv,
        profession=invite.profession_inv,
        situation_matrimoniale=situation_membre,
        baptise=bool(baptise) or bool(invite.deja_baptise),
        date_bapt=baptise.date_bapteme if baptise else None,
        eglise_bapt=baptise.lieu_bapteme if baptise else None,
        commune=invite.commune_inv or 'ABIDJAN',
        quartier=invite.quartier_inv or 'Aucun',
        num_porte='Aucun',
        statut='ACTIF',
        date_statut=aujourd_hui,
        ministere_abrege=ministere_abrege,
        eglise=invite.eglise,
        invite_source_id=invite.pk,
        creerpar=auteur,
        modifierpar=auteur,
    )
    if baptise is not None and not baptise.membre_id:
        Baptise.objects.filter(pk=baptise.pk).update(membre=membre)
    return membre, True


def affecter_membre_ministere(membre, ministere, date_affectation=None, auteur=""):
    """Affecte `membre` à `ministere` (MinistereDepartement). L'affectation
    précédente est clôturée : le membre ne fait plus partie que du nouveau
    ministère. Retourne la nouvelle ligne d'historique."""
    date_affectation = date_affectation or timezone.now().date()
    MembreMinistere.objects.filter(membre=membre, date_fin__isnull=True).update(date_fin=date_affectation)
    ligne = MembreMinistere.objects.create(
        membre=membre, ministere=ministere,
        ministere_libelle=f"{ministere.designation_long} ({ministere.ministere_abrege})",
        ministere_abrege=ministere.ministere_abrege or '',
        date_debut=date_affectation, eglise=membre.eglise or ministere.eglise,
        enregistre_par=auteur,
    )
    Membre.objects.filter(pk=membre.pk).update(
        ministere_abrege=ministere.ministere_abrege,
        date_entree_ministere=date_affectation,
        modifierpar=auteur or membre.modifierpar,
    )
    membre.ministere_abrege = ministere.ministere_abrege
    # Baptisé : on aligne aussi son dossier (si un ministère « au sein de l'église » correspond).
    baptise = Baptise.objects.filter(pk=membre.invite_source_id).first() if membre.invite_source_id else None
    if baptise is not None:
        correspondance = MinistereAuSeinEglise.objects.filter(
            ministere_departement=ministere, eglise=baptise.eglise).first()
        Baptise.objects.filter(pk=baptise.pk).update(
            membre=membre, date_affectation_ministere=date_affectation,
            **({'ministere_affecte': correspondance} if correspondance else {}),
        )
    return ligne


def synchroniser_date_bapteme(baptise):
    """Règle métier : la date du jour de baptême enregistrée dans la classe
    Baptise est LA MÊME dans la fiche Membre (Membre.date_bapt). Baptise est la
    source de vérité ; la fiche membre liée (par `Baptise.membre` ou par
    `Membre.invite_source`) est mise à jour sans déclencher de signal.
    Retourne le nombre de fiches membre alignées."""
    if baptise is None or not baptise.date_bapteme:
        return 0
    cibles = Q(invite_source_id=baptise.pk)
    if baptise.membre_id:
        cibles |= Q(pk=baptise.membre_id)
    return Membre.objects.filter(cibles).update(
        date_bapt=baptise.date_bapteme, baptise=True,
    )


@receiver(post_save, sender=Baptise)
def aligner_date_bapteme_membre(sender, instance, raw=False, **kwargs):
    """À chaque enregistrement d'un baptisé, sa date de baptême est recopiée
    dans la fiche membre correspondante."""
    if raw:
        return
    synchroniser_date_bapteme(instance)


@receiver(post_save, sender=Discipolat)
def creer_membre_apres_discipolat_termine(sender, instance, raw=False, **kwargs):
    """Crée une fiche membre dès que le discipolat est enregistré comme terminé."""
    if raw or instance.statut != 'TERMINE':
        return
    creer_membre_depuis_invite(
        instance, auteur="Système (discipolat terminé)",
    )


@receiver(post_save, sender=Baptise)
def creer_membre_apres_affectation_ministere(sender, instance, **kwargs):
    """Dès qu'un baptisé est affecté à un ministère, il devient membre de
    l'église : une fiche Membre est créée automatiquement dans la table des
    membres (si ce n'est déjà fait), conformément à la règle métier :
    « Affecté le baptisé à un ministère, il s'enregistre directement dans
    la table des membres de l'église »."""
    if not instance.ministere_affecte_id or instance.membre_id:
        return

    ministere_abrege = None
    if instance.ministere_affecte.ministere_departement_id:
        ministere_abrege = instance.ministere_affecte.ministere_departement.ministere_abrege

    membre, cree = creer_membre_depuis_invite(
        instance, ministere_abrege=ministere_abrege,
        date_entree=instance.date_affectation_ministere,
        auteur="Système (affectation ministère)",
    )
    if not cree and ministere_abrege:
        # Fiche déjà créée par un cours terminé : on lui donne ce ministère.
        Membre.objects.filter(pk=membre.pk).update(ministere_abrege=ministere_abrege)
    Baptise.objects.filter(pk=instance.pk).update(membre=membre)

    # Si le baptisé avait un dossier de discipolat en cours, on le marque
    # comme "déclaré membre" du même coup.
    Discipolat.objects.filter(baptise=instance, declare_membre=False).update(
        declare_membre=True, date_declaration_membre=timezone.now().date(), statut='TERMINE',
    )


@receiver(pre_save)
def remplacer_vides_par_aucun(sender, instance, raw=False, **kwargs):
    """Règle « Aucun » : tout champ texte libre vide (NULL ou '') est
    enregistré « Aucun » pour que « None » ne s'affiche jamais."""
    if raw or sender._meta.app_label != 'AppInvite':
        return
    from AppInvite.aucun import VALEUR_VIDE, champs_concernes
    for champ in champs_concernes(sender):
        if getattr(instance, champ.attname, None) in (None, ''):
            setattr(instance, champ.attname, VALEUR_VIDE)


# =====================================================================
#  MODULE FINANCE (par église)
# =====================================================================

class TypeEntree(models.Model):
    """Types d'ENTRÉE d'argent (quête, offrande, dîme, don, aide reçue, ...).
    Liste éditable : un Admin église peut en créer de nouveaux depuis le
    formulaire de saisie si le type voulu n'existe pas encore."""

    libelle = models.CharField(max_length=100, unique=True, verbose_name="Libellé du type d'entrée")
    actif = models.BooleanField(default=True)

    class Meta:
        db_table = "TRESORERIE_TYPES"
        verbose_name = "Type d'entrée"
        verbose_name_plural = "Types d'entrée"
        ordering = ['libelle']

    def __str__(self):
        return self.libelle

    LIBELLE_ENGAGEMENT = "Engagement"

    @classmethod
    def engagement_par_defaut(cls):
        """Type d'entrée « Engagement » (créé au besoin) : imposé à tous les engagements,
        jamais choisi ni affiché par l'utilisateur."""
        type_entree, _ = cls.objects.get_or_create(libelle=cls.LIBELLE_ENGAGEMENT)
        if not type_entree.actif:
            type_entree.actif = True
            type_entree.save(update_fields=['actif'])
        return type_entree


class TypeSortie(models.Model):
    """Types de SORTIE d'argent (charge fixe, entretien, frais de mission,
    investissement, aide accordée, imprévu, ...). Liste éditable, comme les
    types d'entrée, mais distincte."""

    libelle = models.CharField(max_length=100, unique=True, verbose_name="Libellé du type de sortie")
    actif = models.BooleanField(default=True)

    class Meta:
        db_table = "TRESORERIE_TYPES_SORTIE"
        verbose_name = "Type de sortie"
        verbose_name_plural = "Types de sortie"
        ordering = ['libelle']

    def __str__(self):
        return self.libelle


class Tresorerie(models.Model):
    """Un mouvement (entrée et/ou dépense) de la caisse d'une église."""

    eglise = models.ForeignKey(
        'Eglise', on_delete=models.CASCADE, related_name='mouvements_tresorerie',
        verbose_name="Église",
    )
    date = models.DateField(default=timezone.now, verbose_name="Date")
    # TypeEntree : renseigné pour une ENTRÉE (colonne Débit) ;
    # TypeSortie : renseigné pour une SORTIE / dépense (colonne Crédit).
    type_entree = models.ForeignKey(
        TypeEntree, on_delete=models.PROTECT, related_name='mouvements',
        null=True, blank=True, verbose_name="Type d'entrée",
    )
    type_sortie = models.ForeignKey(
        TypeSortie, on_delete=models.PROTECT, related_name='mouvements',
        null=True, blank=True, verbose_name="Type de sortie",
    )
    libelle = models.CharField(max_length=200, verbose_name="Libellé")
    entree = models.DecimalField(
        max_digits=14, decimal_places=2, default=0, verbose_name="Entrée (recette)",
    )
    depense = models.DecimalField(
        max_digits=14, decimal_places=2, default=0, verbose_name="Dépense (charge)",
    )
    piece_justificative = models.FileField(
        upload_to='finance/pieces/', null=True, blank=True, verbose_name="Pièce justificative",
    )
    observation = models.CharField(max_length=250, blank=True, null=True, default="Aucun")
    enregistre_par = models.CharField(
        max_length=100, blank=True, default="Aucun", verbose_name="Enregistré par",
    )
    # Renseigné automatiquement (jamais saisi) : nom de l'utilisateur qui modifie.
    modif_par = models.CharField(
        max_length=100, blank=True, default="", verbose_name="Modifié par",
    )
    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "TRESORERIE"
        verbose_name = "Mouvement de trésorerie"
        verbose_name_plural = "Trésorerie"
        ordering = ['-date', '-id']
        # Accélère les filtres par période et le calcul des soldes (liste, états, Excel).
        indexes = [
            models.Index(fields=['eglise', 'date'], name='tres_eglise_date_idx'),
            models.Index(fields=['date'], name='tres_date_idx'),
        ]

    def __str__(self):
        return f"{self.date} - {self.libelle}"

    @property
    def solde(self):
        """Solde/caisse du mouvement : entrée - dépense."""
        return (self.entree or 0) - (self.depense or 0)

    @property
    def est_versement_engagement(self):
        """True si ce mouvement a été généré par le versement d'un engagement
        (il ne se modifie ni ne se supprime depuis la trésorerie : on passe par
        le versement, sinon le reste à verser de l'engagement serait faux)."""
        return hasattr(self, 'versement_engagement')

    @property
    def est_reservation_salle(self):
        """True si ce mouvement a été généré par la validation d'une réservation de
        salle (il ne se modifie ni ne se supprime depuis la trésorerie)."""
        return hasattr(self, 'reservation_salle')

    @property
    def type_libelle(self):
        """Libellé du type, côté entrée ou côté sortie selon le mouvement."""
        if self.type_entree_id:
            return self.type_entree.libelle
        if self.type_sortie_id:
            return self.type_sortie.libelle
        return ""


class Engagement(models.Model):

    eglise = models.ForeignKey(
        'Eglise', on_delete=models.CASCADE, related_name='engagements',
        verbose_name="Église",
    )
    date_engagement = models.DateField(default=timezone.now, verbose_name="Date de l'engagement")
    # Type d'entrée de trésorerie utilisé pour les versements (« Engagement » par défaut).
    type_entree = models.ForeignKey(
        TypeEntree, on_delete=models.PROTECT, related_name='engagements',
        null=True, blank=True, verbose_name="Type d'entrée",
    )
    objectif_engag = models.CharField(max_length=200, blank=True, default="Aucun", verbose_name="Objectif de l'engagement")
    libelle_engag = models.CharField(max_length=200, verbose_name="Libellé")
    montant_global = models.DecimalField(
        max_digits=14, decimal_places=2, default=0, verbose_name="Montant global",
    )
    piece_justificative = models.FileField(
        upload_to='finance/engagements/', null=True, blank=True, verbose_name="Pièce justificative",
    )
    observation = models.CharField(max_length=250, blank=True, null=True, default="Aucun")
    enregistre_par = models.CharField(
        max_length=100, blank=True, default="Aucun", verbose_name="Enregistré par",
    )
    modif_par = models.CharField(
        max_length=100, blank=True, default="", verbose_name="Modifié par",
    )
    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "ENGAGEMENTS"
        verbose_name = "Engagement"
        verbose_name_plural = "Engagements"
        ordering = ['-date_engagement', '-id']
        indexes = [models.Index(fields=['eglise', 'date_engagement'], name='engag_eglise_date_idx')]

    def __str__(self):
        return f"{self.date_engagement} - {self.libelle_engag}"

    # --- Cumuls (utilisent les valeurs annotées par la liste quand elles existent,
    #     pour éviter une requête par ligne) --------------------------------------
    @property
    def total_engage(self):
        """Somme des montants promis par les personnes inscrites."""
        if hasattr(self, 'agg_engage'):
            return self.agg_engage or 0
        return self.personnes.aggregate(t=models.Sum('montant_pers_engag'))['t'] or 0

    @property
    def total_verse(self):
        """Somme déjà versée par l'ensemble des personnes (= entrée en trésorerie)."""
        if hasattr(self, 'agg_verse'):
            return self.agg_verse or 0
        return self.personnes.aggregate(t=models.Sum('montant_total_verse'))['t'] or 0

    @property
    def reste_a_verser(self):
        """Ce qu'il reste à collecter pour atteindre le montant global."""
        return (self.montant_global or 0) - self.total_verse

    @property
    def reste_a_promettre(self):
        """Part du montant global pour laquelle personne ne s'est encore engagé
        (négatif = engagements supérieurs à l'objectif)."""
        return (self.montant_global or 0) - self.total_engage

    @property
    def est_solde(self):
        return (self.montant_global or 0) > 0 and self.reste_a_verser <= 0

    @property
    def type_libelle(self):
        return self.type_entree.libelle if self.type_entree_id else ""

    def delete(self, *args, **kwargs):
        # Supprimer un engagement retire aussi tous les versements de la trésorerie.
        # Suppression GROUPÉE (quelques requêtes au lieu d'une série par personne / versement) :
        # personnes et versements partent en cascade, puis les lignes de trésorerie générées.
        with transaction.atomic():
            mouvements = list(VersementPersonneEngag.objects.filter(
                personne__engagement=self, mouvement__isnull=False,
            ).values_list('mouvement_id', flat=True))
            resultat = super().delete(*args, **kwargs)
            if mouvements:
                Tresorerie.objects.filter(pk__in=mouvements).delete()
            return resultat

    def synchroniser_tresorerie(self):
        """Met à jour, EN GROUPE (1 lecture + 1 écriture), le libellé / le type / l'église des lignes de
        trésorerie générées par les versements de cet engagement. À appeler seulement si le libellé
        ou le type de l'engagement a changé : inutile de réenregistrer un à un tous les versements."""
        type_entree = self.type_entree
        if type_entree is None:
            type_entree, _ = TypeEntree.objects.get_or_create(libelle="Engagement")
        maintenant = timezone.now()
        mouvements = []
        versements = (VersementPersonneEngag.objects
                      .filter(personne__engagement=self, mouvement__isnull=False)
                      .select_related('personne', 'mouvement'))
        for v in versements:
            mv = v.mouvement
            mv.libelle = f"Versement engagement : {self.libelle_engag} - {v.personne.nom_complet_pie}"[:200]
            mv.type_entree = type_entree
            mv.eglise_id = self.eglise_id
            mv.modif_par = self.modif_par or ""
            mv.modifie_le = maintenant
            mouvements.append(mv)
        if mouvements:
            Tresorerie.objects.bulk_update(
                mouvements, ['libelle', 'type_entree', 'eglise', 'modif_par', 'modifie_le'], batch_size=500)
        return len(mouvements)


class PersonneInscriteEngag(models.Model):
    """Personne inscrite à un engagement (classe FILS).

    `montant_total_verse` est le CUMUL de tous ses versements : il est
    recalculé à chaque versement (jamais saisi). `date_versement` et
    `montant_verse` rappellent le DERNIER versement reçu.

    `statut_engag` :
      - « Soldé »     : montant_total_verse = montant_pers_engag ;
      - « Non payé »  : rien n'a encore été versé ;
      - « Non Soldé » : versé en partie seulement.
    """

    STATUT_SOLDE = "Soldé"
    STATUT_NON_SOLDE = "Non Soldé"
    STATUT_NON_PAYE = "Non payé"
    STATUT_CHOICES = [
        (STATUT_SOLDE, "Soldé"),
        (STATUT_NON_SOLDE, "Non Soldé"),
        (STATUT_NON_PAYE, "Non payé"),
    ]

    engagement = models.ForeignKey(
        Engagement, on_delete=models.CASCADE, related_name='personnes',
        verbose_name="Engagement",
    )
    nom_pie = models.CharField(max_length=100, verbose_name="Nom")
    prenom_pie = models.CharField(max_length=150, blank=True, default="", verbose_name="Prénoms")
    nom_complet_pie = models.CharField(
        max_length=255, db_index=True, editable=False, verbose_name="Nom complet",
    )
    telephone_pie = models.CharField(
        max_length=20, blank=True, default="", verbose_name="Téléphone",
        validators=[validate_optional_phone],
    )
    montant_pers_engag = models.DecimalField(
        max_digits=14, decimal_places=2, default=0, verbose_name="Montant engagé par la personne",
    )
    # Dernier versement reçu (rappel) ; le détail est dans VersementPersonneEngag.
    date_versement = models.DateField(null=True, blank=True, editable=False, verbose_name="Date du dernier versement")
    montant_verse = models.DecimalField(
        max_digits=14, decimal_places=2, default=0, editable=False, verbose_name="Dernier montant versé",
    )
    montant_total_verse = models.DecimalField(
        max_digits=14, decimal_places=2, default=0, editable=False, verbose_name="Montant total versé",
    )
    statut_engag = models.CharField(
        max_length=20, choices=STATUT_CHOICES, default=STATUT_NON_PAYE, editable=False,
        verbose_name="Statut",
    )
    enregistre_par = models.CharField(
        max_length=100, blank=True, default="Aucun", verbose_name="Enregistré par",
    )
    modif_par = models.CharField(
        max_length=100, blank=True, default="", verbose_name="Modifié par",
    )
    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "ENGAGEMENTS_PERSONNES"
        indexes = [
            index_recherche('nom_complet_pie', 'pie_nomcomplet_trgm'),
        ]
        verbose_name = "Personne inscrite à un engagement"
        verbose_name_plural = "Personnes inscrites aux engagements"
        ordering = ['nom_complet_pie', 'id']

    def __str__(self):
        return f"{self.nom_complet_pie} ({self.engagement.libelle_engag})"

    @staticmethod
    def construire_nom_complet(nom, prenom):
        return re.sub(r'\s+', ' ', f"{nom or ''} {prenom or ''}").strip()

    @staticmethod
    def calculer_statut(total_verse, montant_engage):
        total_verse = total_verse or 0
        if total_verse <= 0:
            return PersonneInscriteEngag.STATUT_NON_PAYE
        if total_verse >= (montant_engage or 0):
            return PersonneInscriteEngag.STATUT_SOLDE
        return PersonneInscriteEngag.STATUT_NON_SOLDE

    @property
    def reste_a_verser(self):
        return max((self.montant_pers_engag or 0) - (self.montant_total_verse or 0), 0)

    @property
    def est_solde(self):
        return self.statut_engag == self.STATUT_SOLDE

    def recalculer(self):
        """Cumule les versements : `montant_total_verse`, dernier versement et
        statut sont toujours recalculés depuis les lignes de versement (jamais
        « incrémentés à la main »), donc justes après modification/suppression."""
        versements = self.versements.all()
        total = versements.aggregate(t=models.Sum('montant'))['t'] or 0
        dernier = (versements.order_by('-date', '-pk').only('date', 'montant').first()
                   if total else None)
        self.montant_total_verse = total
        self.date_versement = dernier.date if dernier else None
        self.montant_verse = dernier.montant if dernier else 0
        self.statut_engag = self.calculer_statut(total, self.montant_pers_engag)
        # update() : n'écrase pas « modifie_le » et ne redéclenche aucun signal.
        PersonneInscriteEngag.objects.filter(pk=self.pk).update(
            montant_total_verse=self.montant_total_verse, date_versement=self.date_versement,
            montant_verse=self.montant_verse, statut_engag=self.statut_engag,
        )

    def save(self, *args, **kwargs):
        self.nom_pie = re.sub(r'\s+', ' ', (self.nom_pie or '')).strip().upper()
        self.prenom_pie = re.sub(r'\s+', ' ', (self.prenom_pie or '')).strip().upper()
        self.nom_complet_pie = self.construire_nom_complet(self.nom_pie, self.prenom_pie)
        super().save(*args, **kwargs)
        # Le statut suit une éventuelle modification du montant promis.
        self.recalculer()

    def delete(self, *args, **kwargs):
        # Suppression groupée : versements en cascade, puis leurs lignes de trésorerie en une requête.
        with transaction.atomic():
            mouvements = list(self.versements.filter(mouvement__isnull=False)
                              .values_list('mouvement_id', flat=True))
            resultat = super().delete(*args, **kwargs)
            if mouvements:
                Tresorerie.objects.filter(pk__in=mouvements).delete()
            return resultat


class VersementPersonneEngag(models.Model):
    """Un versement d'une personne inscrite. À l'enregistrement, il est déversé
    automatiquement dans la Trésorerie (ligne « entrée ») et le cumul de la
    personne (`montant_total_verse`) est recalculé."""

    personne = models.ForeignKey(
        PersonneInscriteEngag, on_delete=models.CASCADE, related_name='versements',
        verbose_name="Personne inscrite",
    )
    date = models.DateField(default=timezone.now, verbose_name="Date du versement")
    montant = models.DecimalField(max_digits=14, decimal_places=2, verbose_name="Montant versé")
    observation = models.CharField(max_length=250, blank=True, null=True, default="Aucun")
    # Ligne de trésorerie générée par ce versement (jamais saisie à la main).
    mouvement = models.OneToOneField(
        'Tresorerie', on_delete=models.SET_NULL, null=True, blank=True, editable=False,
        related_name='versement_engagement', verbose_name="Mouvement de trésorerie généré",
    )
    enregistre_par = models.CharField(
        max_length=100, blank=True, default="Aucun", verbose_name="Enregistré par",
    )
    modif_par = models.CharField(
        max_length=100, blank=True, default="", verbose_name="Modifié par",
    )
    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "ENGAGEMENTS_PERSONNES_VERSEMENTS"
        verbose_name = "Versement d'une personne inscrite"
        verbose_name_plural = "Versements des personnes inscrites"
        ordering = ['-date', '-id']

    def __str__(self):
        return f"{self.date} - {self.personne.nom_complet_pie} : {self.montant}"

    @property
    def engagement(self):
        return self.personne.engagement

    @property
    def engagement_id(self):
        return self.personne.engagement_id

    def _deverser_en_tresorerie(self):
        """Crée (ou met à jour) la ligne de trésorerie liée à ce versement."""
        personne = self.personne
        engagement = personne.engagement
        type_entree = engagement.type_entree
        if type_entree is None:
            type_entree, _ = TypeEntree.objects.get_or_create(libelle="Engagement")
        mouvement = self.mouvement or Tresorerie()
        mouvement.eglise_id = engagement.eglise_id
        mouvement.date = self.date
        mouvement.type_entree = type_entree
        mouvement.type_sortie = None
        mouvement.libelle = f"Versement engagement : {engagement.libelle_engag} - {personne.nom_complet_pie}"[:200]
        mouvement.entree = self.montant
        mouvement.depense = 0
        mouvement.observation = self.observation or "Aucun"
        if not mouvement.pk:
            mouvement.enregistre_par = self.enregistre_par or "Aucun"
        mouvement.modif_par = self.modif_par or ""
        mouvement.save()
        if self.mouvement_id != mouvement.pk:
            self.mouvement = mouvement
            super().save(update_fields=['mouvement'])

    def save(self, *args, **kwargs):
        with transaction.atomic():
            super().save(*args, **kwargs)
            self._deverser_en_tresorerie()
            self.personne.recalculer()

    def delete(self, *args, **kwargs):
        with transaction.atomic():
            personne, mouvement = self.personne, self.mouvement
            resultat = super().delete(*args, **kwargs)
            if mouvement is not None:
                mouvement.delete()
            personne.recalculer()
            return resultat


class Bilan(models.Model):
    """Bilan financier (cumul entrées / dépenses / solde) figé pour une
    église (ou pour toutes les églises si `eglise` est vide - cumul global,
    réservé au profil Admin-financier) sur une période donnée. Généré à la
    demande depuis les rapports PDF, et conservé ici pour historique."""

    eglise = models.ForeignKey(
        'Eglise', on_delete=models.CASCADE, null=True, blank=True, related_name='bilans',
        verbose_name="Église (vide = cumul de toutes les églises)",
    )
    periode_debut = models.DateField(verbose_name="Début de période")
    periode_fin = models.DateField(verbose_name="Fin de période")
    total_entrees = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    total_depenses = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    solde = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    genere_le = models.DateTimeField(auto_now_add=True)
    genere_par = models.CharField(max_length=100, blank=True, default="Aucun")

    class Meta:
        db_table = "BILANS_FINANCIERS"
        verbose_name = "Bilan financier"
        verbose_name_plural = "Bilans financiers"
        ordering = ['-periode_fin', '-genere_le']

    def __str__(self):
        cible = self.eglise.nom_eglise if self.eglise_id else "Toutes les églises"
        return f"Bilan {cible} : {self.periode_debut} → {self.periode_fin}"

    @classmethod
    def generer(cls, eglise, periode_debut, periode_fin, genere_par=""):
        """Calcule et archive le bilan d'une église (ou de toutes les
        églises si `eglise` est None) sur [periode_debut, periode_fin]."""
        mouvements = Tresorerie.objects.filter(date__gte=periode_debut, date__lte=periode_fin)
        if eglise is not None:
            mouvements = mouvements.filter(eglise=eglise)
        agg = mouvements.aggregate(
            total_entrees=models.Sum('entree'), total_depenses=models.Sum('depense'),
        )
        total_entrees = agg['total_entrees'] or 0
        total_depenses = agg['total_depenses'] or 0
        return cls.objects.create(
            eglise=eglise, periode_debut=periode_debut, periode_fin=periode_fin,
            total_entrees=total_entrees, total_depenses=total_depenses,
            solde=total_entrees - total_depenses, genere_par=genere_par,
        )
#============== option Ajouter à la location de salle ==========================================
class OptionLocationSalle(models.Model):
    """Options supplémentaires pour la location de salle (ex. : sono, vidéo, ...)
    Chaque option a un prix par jour."""

    eglise = models.ForeignKey(
        'Eglise', on_delete=models.CASCADE, related_name='options_location_salles',
        verbose_name="Église",
    )
    libelle = models.CharField(max_length=100, verbose_name="Libellé de l'option")
    prix_Jour = models.DecimalField(max_digits=14, decimal_places=2, default=0, verbose_name="Prix par jour")
    enregistre_par = models.CharField(max_length=100, blank=True, default="", verbose_name="Enregistré par")
    modif_par = models.CharField(max_length=100, blank=True, default="", verbose_name="Modifié par")
    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "OPTIONS_LOCATION_SALLE"
        verbose_name = "Option de location de salle"
        verbose_name_plural = "Options de location de salle"
        ordering = ['eglise', 'libelle']
        unique_together = ('eglise', 'libelle')

    def __str__(self):
        return f"{self.eglise.nom_eglise} - {self.libelle} : {self.prix_Jour}"


#================prix Location de salle par église ==========================================

class PrixlocationdeBase(models.Model):

    CHOICES_CLIMATISATION = [
        ('Oui', "Oui"),
        ('Non', "Non"),
    ]

    eglise = models.ForeignKey(
        'Eglise', on_delete=models.CASCADE, related_name='prix_locations',
        verbose_name="Église",
    )
    NomSalle = models.CharField(max_length=100, verbose_name="Salle")
    Climatisation = models.CharField(max_length=20, choices=CHOICES_CLIMATISATION, default='Non', verbose_name="Climatisation")
    NatureProgramme = models.CharField(max_length=200, verbose_name="Nature du programme")
    PrixLocation_Jour = models.DecimalField(max_digits=14, decimal_places=2, default=0, verbose_name="Forfait / Jour")
    enregistre_par = models.CharField(max_length=100, blank=True, default="", verbose_name="Enregistré par")
    modif_par = models.CharField(max_length=100, blank=True, default="", verbose_name="Modifié par")
    date_creation = models.DateTimeField(auto_now_add=True, null=True)
    modifie_le = models.DateTimeField(auto_now=True, null=True)

    class Meta:
        db_table = "PRIX_LOCATIONS"
        verbose_name = "Forfait de location"
        verbose_name_plural = "Forfait de locations"
        ordering = ['eglise', 'NomSalle', 'NatureProgramme']
        # Un tarif est défini par salle, nature de programme et climatisation.
        unique_together = ('eglise', 'NomSalle', 'NatureProgramme', 'Climatisation')

    def __str__(self):
        return f"{self.eglise.nom_eglise} - {self.NomSalle} {self.Climatisation} ({self.NatureProgramme}) : {self.PrixLocation_Jour}"
    

#==========================Reservation de salle ==========================================
class ReservationSalle(models.Model):
   
    STATUT_EN_ATTENTE = 'En attente'
    STATUT_VALIDEE = 'Validée'
    STATUT_REFUSEE = 'Annulée'
    STATUT_REPORTEE = 'Reportée'
    STATUTS = (
        (STATUT_EN_ATTENTE, 'En attente'),
        (STATUT_VALIDEE, 'Validée'),
        (STATUT_REFUSEE, 'Annulée'),
        (STATUT_REPORTEE, 'Reportée'),
    )
    # Statuts qui « réclament » la salle : seuls eux sont contrôlés à l'enregistrement.
    STATUTS_QUI_OCCUPENT = (STATUT_EN_ATTENTE, STATUT_VALIDEE)
    LIBELLE_TYPE_ENTREE = "Location de salle"

    eglise = models.ForeignKey(
        'Eglise',
        on_delete=models.CASCADE,
        related_name='reservations_salles',
        verbose_name="Église",
    )
    
    StatusDemande = models.CharField(max_length=50, choices=STATUTS, default=STATUT_EN_ATTENTE, verbose_name="Statut de la demande")
    demandeur = models.CharField(max_length=100, verbose_name="Demandeur de la réservation")
    # Salle + nature de programme choisies = une ligne de PrixlocationdeBase (prix par jour).
    # PROTECT : supprimer un prix de base ne doit jamais supprimer des réservations.
    NomSalle = models.ForeignKey(
        'PrixlocationdeBase', on_delete=models.PROTECT, related_name='reservations',
        verbose_name="Salle réservée",
    )

    date_reservation = models.DateField(default=timezone.now, verbose_name="Date de réservation")
    datedebut_programme = models.DateTimeField(verbose_name="Date et heure de début du programme")
    datefin_programme = models.DateTimeField(verbose_name="Date et heure de fin du programme")
    NatureProgramme = models.CharField(max_length=200, verbose_name="Nature du programme")
    # Prix journalier repris du tarif de base, ou saisi en cas de négociation.
    PrixJour = models.DecimalField(
        max_digits=14, decimal_places=2, default=0, editable=False,
        verbose_name="Forfait par jour",
    )
    PrixJourModifie = models.BooleanField(default=False, editable=False)
    HeuresTotales = models.DecimalField(max_digits=8, decimal_places=2, default=0, editable=True, verbose_name="Heures totales")
    
    # Montant salle peut être ajusté au moment de la réservation.
    MontantSalle = models.DecimalField(
        max_digits=14, decimal_places=2, default=None, null=True, blank=True,
        verbose_name="Montant de la salle",
    )
    MontantSalleModifie = models.BooleanField(default=False, editable=False)
    # PrixLocation est le total salle + options et reste la base des paiements.
    PrixLocation = models.DecimalField(max_digits=14, decimal_places=2, default=0, verbose_name="Montant total à payer")
    AvanceVerse = models.DecimalField(max_digits=14, decimal_places=2, default=0, verbose_name="Avance versée")
    reste_a_payer = models.DecimalField(max_digits=14, decimal_places=2, default=0, verbose_name="Reste à payer")
    TotalPaye = models.DecimalField(max_digits=14, decimal_places=2, default=0, verbose_name="Total payé")
    piece_justificative = models.FileField(upload_to='finance/reservations/', null=True, blank=True, verbose_name="Pièce justificative")
    ValiderPar = models.CharField(max_length=100, blank=True, default="", verbose_name="Validé par")
    # Renseignée automatiquement à la validation : c'est la date de la ligne de trésorerie.
    date_validation = models.DateField(null=True, blank=True, editable=False, verbose_name="Date de validation")
    # Ligne de trésorerie générée à la validation (jamais saisie à la main).
    mouvement = models.OneToOneField(
        'Tresorerie', on_delete=models.SET_NULL, null=True, blank=True, editable=False,
        related_name='reservation_salle', verbose_name="Mouvement de trésorerie généré",
    )
    observation = models.CharField(max_length=250, blank=True, null=True, default="Aucun")
    enregistre_par = models.CharField(
        max_length=100, blank=True, default="Aucun", verbose_name="Enregistré par",
    )
    modif_par = models.CharField(
        max_length=100, blank=True, default="", verbose_name="Modifié par",
    )
    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "RESERVATIONS_SALLES"
        verbose_name = "Réservation de salle"
        verbose_name_plural = "Réservations de salles"
        ordering = ['-date_reservation', '-id']
        indexes = [
            models.Index(fields=['eglise', 'datedebut_programme'], name='resa_eglise_debut_idx'),
        ]

    def __str__(self):
        return f"{self.date_reservation} - {self.nom_salle} : {self.NatureProgramme} : {self.demandeur}"

    @property
    def nom_salle(self):
        """Nom de la salle (NomSalle est une clé étrangère vers PrixlocationdeBase)."""
        return self.NomSalle.NomSalle if self.NomSalle_id else ''

    @property
    def climatisation(self):
        """Climatisation héritée du tarif associé à la salle réservée."""
        return self.NomSalle.get_Climatisation_display() if self.NomSalle_id else ''

    # ------------------------------------------------------------------ état
    @property
    def est_validee(self):
        return self.StatusDemande == self.STATUT_VALIDEE

    @property
    def est_modifiable(self):
        """Une demande validée est figée (règle 2)."""
        return not self.est_validee

    @property
    def couleur(self):
        """Couleur de fond de la nature du programme (calendrier récapitulatif)."""
        from AppInvite.couleurs_programme import couleur_nature
        return couleur_nature(self.NatureProgramme)

    # ----------------------------------------------------- règle 1 : salle libre
    @staticmethod
    def _formater_creneau(valeur):
        if timezone.is_aware(valeur):
            valeur = timezone.localtime(valeur)
        return valeur.strftime('%d/%m/%Y à %H:%M')

    def reservations_en_conflit(self):
        """Demandes DÉJÀ ACCORDÉES (Validée) qui occupent la même salle de la même
        église sur un créneau qui chevauche celui-ci. Deux créneaux qui se
        touchent seulement (fin = début suivant) ne sont pas en conflit."""
        if not (self.eglise_id and self.NomSalle_id and self.datedebut_programme and self.datefin_programme):
            return ReservationSalle.objects.none()
        # Même SALLE (quelle que soit la nature du programme, donc quelle que soit la ligne
        # de prix choisie) : on compare le nom de la salle.
        salle = ' '.join(self.nom_salle.split())
        conflits = ReservationSalle.objects.filter(
            eglise_id=self.eglise_id,
            StatusDemande=self.STATUT_VALIDEE,
            NomSalle__NomSalle__iexact=salle,
            datedebut_programme__lt=self.datefin_programme,
            datefin_programme__gt=self.datedebut_programme,
        )
        if self.pk:
            conflits = conflits.exclude(pk=self.pk)
        return conflits

    def verifier_disponibilite(self):
        """Lève « Salle non disponible » si la salle est déjà accordée sur ce créneau."""
        if self.StatusDemande not in self.STATUTS_QUI_OCCUPENT:
            return
        conflit = self.reservations_en_conflit().order_by('datedebut_programme').first()
        if conflit is not None:
            raise ValidationError(
                f"Salle non disponible : « {conflit.nom_salle} » est déjà accordée du "
                f"{self._formater_creneau(conflit.datedebut_programme)} au "
                f"{self._formater_creneau(conflit.datefin_programme)} "
                f"pour « {conflit.NatureProgramme} » (demandeur : {conflit.demandeur})."
            )

    # ------------------------------------------------ règle 2 : validée = figée
    MESSAGE_FIGEE = "Cette demande est validée : elle ne peut plus être modifiée ni supprimée."

    def verifier_modifiable(self):
        """Lève une erreur si la demande est déjà « Validée » EN BASE (on compare
        avec l'état enregistré, pas avec l'objet en mémoire : sinon la validation
        elle-même, qui change le statut, serait refusée)."""
        if not self.pk:
            return
        ancien = ReservationSalle.objects.filter(pk=self.pk).values_list('StatusDemande', flat=True).first()
        if ancien == self.STATUT_VALIDEE:
            raise ValidationError(self.MESSAGE_FIGEE)

    # ------------------------------------------------------------- montants
    @staticmethod
    def calculer_heures(debut, fin):
        """Heures totales = fin - début, en heures décimales arrondies au centième"""
        if not debut or not fin or fin <= debut:
            return Decimal('0.00')
        heures = Decimal(str((fin - debut).total_seconds())) / Decimal(3600)
        return heures.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    def calculer_prix(self):
        """Calcule le montant journalier de salle et ajoute les options sélectionnées.

        Le tarif de base est repris à chaque enregistrement tant que la demande n'est pas
        validée et que le prix journalier n'a pas été négocié. `_garder_prix` conserve le
        tarif enregistré au moment de la validation."""
        # Les heures déjà renseignées (calculées ou corrigées à la main par le formulaire) sont
        # conservées ; elles ne sont calculées d'après début/fin que lorsqu'elles sont vides ou à 0.
        if not self.HeuresTotales:
            self.HeuresTotales = self.calculer_heures(self.datedebut_programme, self.datefin_programme)
        if self.NomSalle_id and not self.PrixJourModifie and not (
            getattr(self, '_garder_prix', False) and self.PrixJour
        ):
            self.PrixJour = self.NomSalle.PrixLocation_Jour or Decimal('0.00')
        jours = self.jours_calendaires(self.datedebut_programme, self.datefin_programme)
        montant_calcule = (
            Decimal(self.PrixJour or 0) * Decimal(jours)
        ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if not self.MontantSalleModifie or self.MontantSalle is None:
            self.MontantSalle = montant_calcule
        if hasattr(self, '_options_a_enregistrer'):
            montant_options = sum(
                (Decimal(prix) * Decimal(jours) for _, prix, jours in self._options_a_enregistrer),
                Decimal('0.00'),
            )
        elif self.pk:
            montant_options = sum(
                (ligne.total for ligne in self.options_selectionnees.all()),
                Decimal('0.00'),
            )
        else:
            montant_options = Decimal('0.00')
        self.PrixLocation = (Decimal(self.MontantSalle or 0) + montant_options).quantize(
            Decimal('0.01'), rounding=ROUND_HALF_UP,
        )

    @staticmethod
    def jours_calendaires(debut, fin):
        """Nombre de jours calendaires inclus, avec un minimum d'un jour."""
        if not debut or not fin or fin.date() < debut.date():
            return 1
        return (fin.date() - debut.date()).days + 1

    @property
    def jours_factures(self):
        return self.jours_calendaires(self.datedebut_programme, self.datefin_programme)

    def recalculer_montants(self):
        """Total payé = au moins l'avance ; reste à payer = prix - total payé."""
        self.calculer_prix()
        prix = self.PrixLocation or 0
        avance = self.AvanceVerse or 0
        total = max(self.TotalPaye or 0, avance)
        self.PrixLocation, self.AvanceVerse, self.TotalPaye = prix, avance, total
        self.reste_a_payer = max(prix - total, 0)

    def clean(self):
        super().clean()
        erreurs = {}
        if self.MontantSalle is not None and self.MontantSalle < 0:
            erreurs['MontantSalle'] = "Le montant de la salle ne peut pas être négatif."
        for option, prix, _ in getattr(self, '_options_a_enregistrer', ()):
            if option.eglise_id != self.eglise_id:
                erreurs['NomSalle'] = "Cette option n'appartient pas à l'église de la réservation."
                break
            if prix < 0:
                erreurs['MontantSalle'] = "Le prix d'une option ne peut pas être négatif."
                break
        if (self.NomSalle_id and self.eglise_id
                and self.NomSalle.eglise_id != self.eglise_id):
            raise ValidationError("Cette salle n'appartient pas à l'église de la réservation.")
        if (self.datedebut_programme and self.datefin_programme
                and self.datefin_programme <= self.datedebut_programme):
            erreurs['datefin_programme'] = "La fin du programme doit être postérieure à son début."
        self.calculer_prix()
        prix = self.PrixLocation or 0
        avance = self.AvanceVerse or 0
        total = self.TotalPaye or 0
        if avance > prix:
            erreurs['AvanceVerse'] = "L'avance versée ne peut pas dépasser le prix de location."
        if max(total, avance) > prix:
            erreurs['TotalPaye'] = "Le total payé ne peut pas dépasser le prix de location."
        if erreurs:
            raise ValidationError(erreurs)
        self.verifier_modifiable()
        self.verifier_disponibilite()

    # ------------------------------------------------------- règle 3 : trésorerie
    def _deverser_en_tresorerie(self):
        """Verse le montant encaissé en « entrée » de la trésorerie (une seule fois)."""
        if (self.StatusDemande != self.STATUT_VALIDEE or self.mouvement_id
                or not self.TotalPaye or self.TotalPaye <= 0):
            return
        type_entree, _ = TypeEntree.objects.get_or_create(libelle=self.LIBELLE_TYPE_ENTREE)
        auteur = self.ValiderPar if self.ValiderPar not in ('', 'Aucun') else (self.modif_par or 'Système')
        mouvement = Tresorerie.objects.create(
            eglise_id=self.eglise_id,
            date=self.date_validation or timezone.localdate(),
            type_entree=type_entree,
            libelle=f"Location salle {self.nom_salle} : {self.NatureProgramme} ({self.demandeur})"[:200],
            entree=self.TotalPaye,
            depense=0,
            observation=f"Réservation de salle n° {self.pk}",
            enregistre_par=auteur[:100],
            modif_par='',
        )
        # update() : la demande est maintenant validée, un save() serait refusé (règle 2).
        ReservationSalle.objects.filter(pk=self.pk).update(mouvement=mouvement)
        self.mouvement = mouvement

    def save(self, *args, **kwargs):
        with transaction.atomic():
            # Verrou sur l'église : deux validations simultanées de la même salle
            # sont traitées l'une après l'autre (la seconde verra la première).
            Eglise.objects.select_for_update().filter(pk=self.eglise_id).first()
            self.verifier_modifiable()
            self.recalculer_montants()
            self.verifier_disponibilite()
            if self.est_validee:
                if not self.date_validation:
                    self.date_validation = timezone.localdate()
                if self.ValiderPar in ('', 'Aucun'):
                    self.ValiderPar = (self.modif_par or self.enregistre_par or '')[:100]
            super().save(*args, **kwargs)
            if hasattr(self, '_options_a_enregistrer'):
                ReservationSalleOption.objects.filter(reservation=self).delete()
                ReservationSalleOption.objects.bulk_create([
                    ReservationSalleOption(
                        reservation=self, option=option, libelle=option.libelle,
                        prix_jour=prix, jours=jours,
                    )
                    for option, prix, jours in self._options_a_enregistrer
                ])
                self.recalculer_montants()
                super().save(update_fields=['PrixLocation', 'reste_a_payer'])
            self._deverser_en_tresorerie()

    def delete(self, *args, **kwargs):
        if self.est_validee:
            raise ValidationError(self.MESSAGE_FIGEE)
        return super().delete(*args, **kwargs)


class ReservationSalleOption(models.Model):
    """Option facturée pour une réservation, avec prix et libellé figés à la saisie."""

    reservation = models.ForeignKey(
        ReservationSalle, on_delete=models.CASCADE, related_name='options_selectionnees',
    )
    option = models.ForeignKey(
        OptionLocationSalle, on_delete=models.PROTECT,
        related_name='reservations',
    )
    libelle = models.CharField(max_length=100, verbose_name="Option")
    prix_jour = models.DecimalField(max_digits=14, decimal_places=2, verbose_name="Prix par jour")
    jours = models.PositiveIntegerField(default=1, verbose_name="Jours")

    class Meta:
        db_table = "RESERVATIONS_SALLES_OPTIONS"
        verbose_name = "Option de réservation de salle"
        verbose_name_plural = "Options de réservation de salle"
        ordering = ['pk']

    @property
    def total(self):
        return (self.prix_jour * self.jours).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    def __str__(self):
        return f"{self.libelle} ({self.jours} j) : {self.total}"
  #=========================Activité ==========================================

class Culte(models.Model):
    
    eglise = models.ForeignKey(
        'Eglise', on_delete=models.CASCADE, related_name='cultes',
        verbose_name="Église",
    )
    date_Culte = models.DateField(verbose_name="Date du culte")
    NomCompletOrateurCulte = models.CharField(max_length=150, blank=True, null=True, verbose_name="Nom complet de l'orateur")
    FonctionOrateurCulte = models.CharField(max_length=150, blank=True, null=True, verbose_name="Fonction de l'orateur")
    ThemeTraiteCulte = models.CharField(max_length=200, blank=True, null=True, verbose_name="Thème traité")
    RefBibliqueCulte = models.TextField(blank=True, null=True, verbose_name="Référence biblique")
    ResumeMessageCulte = models.TextField(blank=True, null=True, verbose_name="Résumé du message")
    
    enregistre_par = models.CharField(max_length=100, blank=True, default="", verbose_name="Enregistré par")
    modif_par = models.CharField(max_length=100, blank=True, default="", verbose_name="Modifié par")
    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)
    class Meta:
        db_table = "CULTES"
        verbose_name = "Culte"
        verbose_name_plural = "Cultes"
        ordering = ['-date_Culte', '-id']

    def __str__(self):
        return f"{self.date_Culte} - {self.ThemeTraiteCulte or 'Culte'} ({self.eglise.nom_eglise})"

    #=========================Activité ==========================================

class ProgrammeActivite(models.Model):
    """Programme d'activité d'une église (ex. culte, réunion, activité spéciale).
    Sert à alimenter le calendrier et les rapports."""
    Choix_NatureProgramme = [
        ('Culte', "Culte"),
        ('Réunion', "Réunion"),
        ('Activité spéciale', "Activité spéciale"),
        ('Conférence', "Conférence"),
        ('Séminaire', "Séminaire"),
        ('Formation', "Formation"),
        ('Concert', "Concert"),
        ('Veille', "Veillée"),
        ('Théatre', "Théâtre"),
        ('Autre', "Autre"),
        
    ]

    eglise = models.ForeignKey(
        'Eglise', on_delete=models.CASCADE, related_name='programmes_activites',
        verbose_name="Église",
    )
    date_programmeActivite = models.DateField(verbose_name="Date du programme d'activité")
    nature_programmeActivite = models.CharField(max_length=200, choices=Choix_NatureProgramme, verbose_name="Nature du programme d'activité")
    NCResponsableProgrammeActivite = models.CharField(max_length=150, blank=True, null=True, verbose_name="Responsable de l'activité")
    TitreResponsableProgrammeActivite = models.CharField(max_length=100, blank=True, null=True, verbose_name="Titre du responsable")
    ContactResponsableProgrammeActivite = models.CharField(max_length=100, blank=True, null=True, verbose_name="Contact du responsable")
    ModerateurProgrammeActivite = models.CharField(max_length=150, blank=True, null=True, verbose_name="Modérateur de l'activité")
    

    enregistre_par = models.CharField(max_length=100, blank=True, default="", verbose_name="Enregistré par")
    modif_par = models.CharField(max_length=100, blank=True, default="", verbose_name="Modifié par")
    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)
    class Meta:
        db_table = "ACTIVITES"
        verbose_name = "Activité"
        verbose_name_plural = "Activités"
        ordering = ['-date_programmeActivite', '-id']

    def __str__(self):
        return f"{self.date_programmeActivite} - {self.nature_programmeActivite or 'Programme'} ({self.eglise.nom_eglise})"

class SainteCene(models.Model):
   
    eglise = models.ForeignKey(
        'Eglise', on_delete=models.CASCADE, related_name='sainte_cènes',
        verbose_name="Église",
    )
    DateSainteCene = models.DateField(verbose_name="Date de la Sainte Cène")
    
    NbreHommesSaintecenePri = models.PositiveIntegerField(default=0, verbose_name="Nombre d'hommes ")
    NbreFemmesSaintecenePri = models.PositiveIntegerField(default=0, verbose_name="Nombre de femmes ")
    NbreTotalSaintecenePri = models.PositiveIntegerField(default=0, verbose_name="Nombre total")
    enregistre_par = models.CharField(max_length=100, blank=True, default="", verbose_name="Enregistré par")
    date_creation = models.DateTimeField(auto_now_add=True)
   
   
    class Meta:
        db_table = "SAINTE_CENE"
        verbose_name = "Sainte Cène"
        verbose_name_plural = "Saintes Cènes"
        ordering = ['-DateSainteCene', '-id']

    def __str__(self):
        return f"Sainte Cène du {self.DateSainteCene} - {self.eglise.nom_eglise}"


# =====================================================================
#  MODULE INVENTAIRES (rattaché à une église)
#
#  Materiel         : le catalogue du matériel de l'église (référentiel).
#  Inventaire       : le « PÈRE » (en-tête, comme une facture). UN SEUL modèle pour les
#                     trois types, seul `type_inventaire` change :
#                       BASE  = Stock de référence (photo générale, sans événement)
#                       AVANT = inventaire avant activité (lié à un événement)
#                       APRES = inventaire après activité (même événement)
#  LigneInventaire  : le « FILS » (une ligne par matériel compté).
#
#  Seul l'inventaire APRÈS a un écart : quantité constatée APRÈS - quantité constatée AVANT
#  (même matériel, même événement). Il donne les pertes, casses et consommations de l'activité.
#  L'inventaire AVANT n'a ni référence ni écart : il fixe seulement le point de départ.
# =====================================================================

class Materiel(models.Model):
    """Un article du catalogue de matériel d'une église (chaise, sono, câble, ...).

    Les lignes d'inventaire pointent vers lui (PROTECT) : un matériel déjà compté dans un
    inventaire ne peut pas être supprimé, on le désactive (actif = False)."""

    eglise = models.ForeignKey(
        'Eglise', on_delete=models.CASCADE, related_name='materiels',
        verbose_name="Église",
    )
    code_materiel = models.CharField(max_length=30, blank=True, default="", verbose_name="Code")
    designation = models.CharField(max_length=150, verbose_name="Désignation")
    categorie = models.CharField(max_length=100, blank=True, default="", verbose_name="Catégorie")
    unite = models.CharField(max_length=30, default="Unité", verbose_name="Unité")
    description = models.TextField(blank=True, default="", verbose_name="Description")
    actif = models.BooleanField(default=True, verbose_name="Actif")
    enregistre_par = models.CharField(max_length=100, blank=True, default="", verbose_name="Enregistré par")
    modif_par = models.CharField(max_length=100, blank=True, default="", verbose_name="Modifié par")
    date_creation = models.DateTimeField(auto_now_add=True, null=True)
    modifie_le = models.DateTimeField(auto_now=True, null=True)

    class Meta:
        db_table = "MATERIELS"
        verbose_name = "Matériel"
        verbose_name_plural = "Matériels"
        ordering = ['designation']
        constraints = [
            models.UniqueConstraint(fields=['eglise', 'designation'], name='unique_materiel_eglise_designation'),
        ]

    def __str__(self):
        return self.designation


class Inventaire(models.Model):
    """En-tête d'un inventaire (type BASE, AVANT ou APRES) d'une église."""

    TYPE_BASE = 'BASE'
    TYPE_AVANT = 'AVANT'
    TYPE_APRES = 'APRES'
    TYPE_CHOICES = [
        (TYPE_BASE, "Stock de référence"),
        (TYPE_AVANT, "Inventaire avant activité"),
        (TYPE_APRES, "Inventaire après activité"),
    ]
    TYPES_AVEC_EVENEMENT = (TYPE_AVANT, TYPE_APRES)

    eglise = models.ForeignKey(
        'Eglise', on_delete=models.CASCADE, related_name='inventaires',
        verbose_name="Église",
    )
    type_inventaire = models.CharField(
        max_length=10, choices=TYPE_CHOICES, db_index=True, verbose_name="Type d'inventaire",
    )
    # Événement = un programme d'activité (menu Évènements > Programme). Obligatoire pour AVANT
    # et APRES, interdit pour BASE (contrainte de base de données ci-dessous).
    evenement = models.ForeignKey(
        'ProgrammeActivite', on_delete=models.PROTECT, null=True, blank=True,
        related_name='inventaires', verbose_name="Événement",
    )
    # Inventaire à partir duquel celui-ci a été pré-rempli (BASE pour AVANT, AVANT pour APRES).
    inventaire_source = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='inventaires_derives', verbose_name="Inventaire source",
    )
    date_inventaire = models.DateField(verbose_name="Date de l'inventaire")
    libelle = models.CharField(max_length=150, verbose_name="Libellé")
    responsable = models.CharField(max_length=150, blank=True, default="", verbose_name="Responsable de l'inventaire")
    observation = models.TextField(blank=True, default="", verbose_name="Observation")
    enregistre_par = models.CharField(max_length=100, blank=True, default="", verbose_name="Enregistré par")
    modif_par = models.CharField(max_length=100, blank=True, default="", verbose_name="Modifié par")
    date_creation = models.DateTimeField(auto_now_add=True, null=True)
    modifie_le = models.DateTimeField(auto_now=True, null=True)

    class Meta:
        db_table = "INVENTAIRES"
        verbose_name = "Inventaire"
        verbose_name_plural = "Inventaires"
        ordering = ['-date_inventaire', '-id']
        indexes = [
            models.Index(fields=['eglise', 'type_inventaire', 'date_inventaire'], name='inv_eglise_type_date_idx'),
        ]
        constraints = [
            # Un seul inventaire AVANT et un seul APRES par événement.
            models.UniqueConstraint(
                fields=['eglise', 'evenement', 'type_inventaire'],
                condition=Q(evenement__isnull=False),
                name='unique_inventaire_evenement_type',
            ),
            # BASE : jamais d'événement ; AVANT / APRES : toujours un événement.
            models.CheckConstraint(
                condition=(
                    Q(type_inventaire='BASE', evenement__isnull=True)
                    | Q(type_inventaire__in=['AVANT', 'APRES'], evenement__isnull=False)
                ),
                name='inventaire_evenement_selon_type',
            ),
        ]

    def __str__(self):
        return f"{self.get_type_inventaire_display()} - {self.libelle} ({self.date_inventaire})"

    @property
    def a_un_evenement(self):
        return self.type_inventaire in self.TYPES_AVEC_EVENEMENT

    @property
    def a_un_ecart(self):
        """Seul l'inventaire APRÈS affiche un écart (après - avant) ; AVANT et BASE n'en ont pas."""
        return self.type_inventaire == self.TYPE_APRES

    def inventaire_avant_lie(self):
        """Pour un inventaire APRÈS : l'inventaire AVANT du même événement (ou None)."""
        if self.type_inventaire != self.TYPE_APRES or not self.evenement_id:
            return None
        return Inventaire.objects.filter(
            eglise_id=self.eglise_id, type_inventaire=self.TYPE_AVANT, evenement_id=self.evenement_id,
        ).first()

    def quantites_avant(self):
        """{matériel: quantité constatée AVANT} pour un inventaire APRÈS ({} sinon ou si pas d'avant)."""
        avant = self.inventaire_avant_lie()
        if avant is None:
            return {}
        return dict(avant.lignes.values_list('materiel_id', 'quantite_constatee'))

    def lignes_avec_ecart(self):
        """Lignes de l'inventaire, chacune enrichie de `quantite_avant` et `ecart`.

        APRÈS : ecart = quantité constatée après - quantité constatée avant (même matériel). Si le
        matériel n'a pas été compté avant, quantite_avant et ecart valent None (aucun calcul possible).
        AVANT / BASE : quantite_avant et ecart valent toujours None.
        """
        lignes = list(self.lignes.select_related('materiel'))
        avant = self.quantites_avant() if self.a_un_ecart else {}
        for l in lignes:
            l.quantite_avant = avant.get(l.materiel_id)
            l.ecart = None if l.quantite_avant is None else l.quantite_constatee - l.quantite_avant
        return lignes

    def clean(self):
        erreurs = {}
        if self.type_inventaire == self.TYPE_BASE and self.evenement_id:
            erreurs['evenement'] = "Le stock de référence n'est lié à aucun événement."
        if self.type_inventaire in self.TYPES_AVEC_EVENEMENT and not self.evenement_id:
            erreurs['evenement'] = "Choisissez l'événement concerné."
        if self.evenement_id and self.eglise_id and self.evenement.eglise_id != self.eglise_id:
            erreurs['evenement'] = "Cet événement n'appartient pas à cette église."
        if erreurs:
            raise ValidationError(erreurs)


class LigneInventaire(models.Model):
    """Une ligne (le « fils ») : la quantité comptée d'un matériel dans un inventaire."""

    ETAT_BON = 'BON'
    ETAT_USE = 'USE'
    ETAT_ENDOMMAGE = 'ENDOMMAGE'
    ETAT_HORS_SERVICE = 'HS'
    ETAT_CHOICES = [
        (ETAT_BON, "Bon état"),
        (ETAT_USE, "Usé"),
        (ETAT_ENDOMMAGE, "Endommagé"),
        (ETAT_HORS_SERVICE, "Hors service"),
    ]

    MOTIF_PERTE = 'PERTE'
    MOTIF_CASSE = 'CASSE'
    MOTIF_CONSOMMATION = 'CONSOMMATION'
    MOTIF_AUTRE = 'AUTRE'
    MOTIF_CHOICES = [
        (MOTIF_PERTE, "Perte"),
        (MOTIF_CASSE, "Casse"),
        (MOTIF_CONSOMMATION, "Consommation"),
        (MOTIF_AUTRE, "Autre"),
    ]

    inventaire = models.ForeignKey(
        Inventaire, on_delete=models.CASCADE, related_name='lignes', verbose_name="Inventaire",
    )
    materiel = models.ForeignKey(
        Materiel, on_delete=models.PROTECT, related_name='lignes_inventaire', verbose_name="Matériel",
    )
    quantite_constatee = models.PositiveIntegerField(default=0, verbose_name="Quantité constatée")
    etat = models.CharField(max_length=12, choices=ETAT_CHOICES, default=ETAT_BON, verbose_name="État")
    motif_ecart = models.CharField(
        max_length=15, choices=MOTIF_CHOICES, blank=True, default="", verbose_name="Motif de l'écart",
    )
    observation = models.CharField(max_length=255, blank=True, default="", verbose_name="Observation")

    class Meta:
        db_table = "LIGNES_INVENTAIRE"
        verbose_name = "Ligne d'inventaire"
        verbose_name_plural = "Lignes d'inventaire"
        ordering = ['materiel__designation', 'id']
        constraints = [
            models.UniqueConstraint(fields=['inventaire', 'materiel'], name='unique_ligne_inventaire_materiel'),
        ]

    def __str__(self):
        return f"{self.materiel.designation} : {self.quantite_constatee}"
