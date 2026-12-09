"""Library is its own app with its own data model: nothing in the library
schema references Collections.

Library used to keep its tables in the collections schema and point into
Collections for its names (people and organizations), subjects, shelving
locations and museum objects. A library heading belongs in a library
authority file, not in the list of donors, lenders and artists, so those
links were replaced with Library's own tables (7d03c414d1f7). These tests
keep it that way, in the models and in the database the migrations build.
"""
from __future__ import annotations

import ast
import pathlib

import pytest
from sqlalchemy import text

import app.models  # noqa: F401 - populate the metadata
from app.database import Base

_BACKEND = pathlib.Path(__file__).resolve().parents[1]
_LIBRARY_CODE = [
    _BACKEND / "app" / "models" / "library.py",
    _BACKEND / "app" / "fastapi_app" / "routers" / "library.py",
    _BACKEND / "app" / "fastapi_app" / "routers" / "library_authorities.py",
    _BACKEND / "app" / "fastapi_app" / "schemas" / "library.py",
    _BACKEND / "app" / "services" / "library_locations.py",
]
# Shared platform tables a library table may reference: organizations, users,
# and media files (Media is the app every app attaches files through).
_ALLOWED_TARGET_SCHEMAS = {"library", "public", "media", None}
# And the connections to other systems that an organization has, which
# interlibrary loan keeps its own among.
_ALLOWED_TARGETS = {"flow.connector_instances"}


def _library_tables():
    return [t for t in Base.metadata.tables.values() if t.schema == "library"]


def test_every_library_model_lives_in_the_library_schema():
    names = {t.name for t in _library_tables()}
    assert {
        "bib_records", "bib_holdings", "bib_items", "bib_record_names", "bib_record_subjects",
        "names", "subjects", "shelving_locations", "bib_record_media", "bib_item_media",
        "material_types", "loan_types", "patron_categories", "patrons", "patron_blocks", "patron_login_tokens",
        "requests", "request_uses", "visits", "loan_policies", "circulation_rules", "loans", "closures", "holds",
    } <= names
    for table in Base.metadata.tables.values():
        if table.name.startswith("bib_"):
            assert table.schema == "library", f"{table.fullname} is outside the library schema"


@pytest.mark.parametrize("table", _library_tables(), ids=lambda t: t.fullname)
def test_no_library_table_references_collections(table):
    for fk in table.foreign_keys:
        target = fk.column.table
        assert target.schema in _ALLOWED_TARGET_SCHEMAS or target.fullname in _ALLOWED_TARGETS, (
            f"{table.fullname}.{fk.parent.name} references {target.fullname}: "
            "Library has no link into Collections"
        )


def test_library_code_does_not_use_collections_models():
    """The Library models, routers and services import no Collections model."""
    collections_models = {
        t.name for t in Base.metadata.tables.values() if t.schema == "collections"
    }
    collections_classes = {
        mapper.class_.__name__
        for mapper in Base.registry.mappers
        if mapper.local_table is not None and getattr(mapper.local_table, "schema", None) == "collections"
    }
    assert collections_models and collections_classes
    for path in _LIBRARY_CODE:
        tree = ast.parse(path.read_text())
        imported = {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app.models")
            for alias in node.names
        }
        used = imported & collections_classes
        assert not used, f"{path.name} imports Collections models {sorted(used)}"


def test_the_database_agrees(db_session):
    """The foreign keys the migrations and create_all actually built."""
    rows = db_session.execute(text("""
        SELECT tc.table_name, kcu.column_name, ccu.table_schema, ccu.table_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON kcu.constraint_name = tc.constraint_name AND kcu.table_schema = tc.table_schema
        JOIN information_schema.constraint_column_usage ccu
          ON ccu.constraint_name = tc.constraint_name AND ccu.constraint_schema = tc.table_schema
        WHERE tc.constraint_type = 'FOREIGN KEY' AND tc.table_schema = 'library'
    """)).all()
    assert rows, "no foreign keys found in the library schema"
    into_collections = [r for r in rows if r[2] == "collections"]
    assert not into_collections, f"library foreign keys into collections: {into_collections}"
