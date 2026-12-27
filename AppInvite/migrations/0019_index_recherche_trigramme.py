"""Index « trigramme » pour accélérer les recherches `icontains` (PostgreSQL).

Les recherches de l'application (nom, prénoms, téléphone...) utilisent
`champ__icontains='texte'`, que Django traduit en
`UPPER(champ) LIKE UPPER('%texte%')`. Avec un « % » au début, un index
classique est inutilisable : PostgreSQL lit toute la table à chaque frappe.
Un index GIN `gin_trgm_ops` sur UPPER(champ) (extension `pg_trgm`) règle ça.

Prérequis : l'utilisateur PostgreSQL de l'application doit pouvoir exécuter
`CREATE EXTENSION pg_trgm` (propriétaire de la base suffit à partir de
PostgreSQL 13 ; sinon, un administrateur lance une fois, sur la base :
`CREATE EXTENSION IF NOT EXISTS pg_trgm;`).

Cette migration ne fait rien si la base n'est pas PostgreSQL (ex. SQLite en test).
"""
import django.contrib.postgres.indexes
import django.db.models.functions.text
from django.contrib.postgres.operations import TrigramExtension
from django.db import migrations


class AddIndexPostgres(migrations.AddIndex):
    """AddIndex exécuté uniquement sur PostgreSQL (les index GIN n'existent pas ailleurs)."""

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        if schema_editor.connection.vendor == 'postgresql':
            super().database_forwards(app_label, schema_editor, from_state, to_state)

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        if schema_editor.connection.vendor == 'postgresql':
            super().database_backwards(app_label, schema_editor, from_state, to_state)


def _trgm(champ, nom):
    return django.contrib.postgres.indexes.GinIndex(
        django.contrib.postgres.indexes.OpClass(
            django.db.models.functions.text.Upper(champ), name='gin_trgm_ops'),
        name=nom,
    )


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0018_index_finance_periodes'),
    ]

    operations = [
        TrigramExtension(),
        AddIndexPostgres('invite', _trgm('nom_complet', 'inv_nomcomplet_trgm')),
        AddIndexPostgres('invite', _trgm('nom_inv', 'inv_nom_trgm')),
        AddIndexPostgres('invite', _trgm('prenoms_inv', 'inv_prenoms_trgm')),
        AddIndexPostgres('invite', _trgm('telephone_inv', 'inv_tel_trgm')),
        AddIndexPostgres('membre', _trgm('nom_complet', 'mem_nomcomplet_trgm')),
        AddIndexPostgres('membre', _trgm('nom', 'mem_nom_trgm')),
        AddIndexPostgres('membre', _trgm('prenoms', 'mem_prenoms_trgm')),
        AddIndexPostgres('pasteur', _trgm('nom_complet', 'pst_nomcomplet_trgm')),
        AddIndexPostgres('personneinscriteengag', _trgm('nom_complet_pie', 'pie_nomcomplet_trgm')),
    ]
