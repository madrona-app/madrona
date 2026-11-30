"""library_own_schema

Revision ID: 7d03c414d1f7
Revises: fd2990536350
Create Date: 2026-11-29 15:00:00.000000

Gives Library its own data model, in its own schema, with no reference into
Collections.

Library became its own app in 7d56f4197060, but its tables stayed in the
collections schema and pointed into Collections: names were Collections
people and organizations (collections.constituents), subjects were Collections
subject authorities, holdings were shelved at Collections storage locations,
and an item could point at a museum object. A library heading belongs in a
library authority file, controlled the way library catalogs control them
(Library of Congress name and subject authority identifiers), not in the list
of donors, lenders and artists.

Upgrade:
- creates the library schema;
- moves bib_records, bib_holdings and bib_items into it (ALTER TABLE ... SET
  SCHEMA keeps their rows, constraints, indexes and row-level security
  policies);
- creates library.names, library.subjects and library.shelving_locations, the
  library's own authority files and shelving locations;
- copies every Collections person, subject and location a library record uses
  into them, keeping its id, and repoints the record's links at the copy;
- replaces the link tables (collections.bib_record_constituents and
  collections.bib_record_subjects) with library.bib_record_names and
  library.bib_record_subjects, carrying every link over;
- drops bib_items.collection_object_id: Library has no link into Collections;
- creates library.bib_record_media and library.bib_item_media, one join table
  per entity like collection_object_media and constituent_media.

The Collections records the copies came from are left exactly as they are.

A database built from scratch takes the other path. The consolidated
migration (33d81a377dc7) runs Base.metadata.create_all from the current
models, so the library tables already exist, in their final shape, before
this migration runs; b7a3e91c4d62 then creates empty collections.bib_* tables
beside them on the way here. Those are dropped. They can only be empty on that
path, and if one somehow holds rows the upgrade stops rather than drop them.

Downgrade moves the tables back to collections and restores the old link
tables and columns. Links come back for every library name, subject and
location whose id still exists on the Collections side, which covers
everything this upgrade copied; ones created in Library afterwards have no
Collections counterpart and are dropped. Item links to museum objects cannot
be restored.

Row-level security for the new tables is applied by seeds/seed_rls_policies.py
at boot, as for every other table; grants on the new schema by
seeds/seed_app_role_grants.py.

# MADRONA_MIGRATION_STRATEGY: owner
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "7d03c414d1f7"
down_revision: Union[str, None] = "fd2990536350"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


_NAME_TYPES = "'personal', 'corporate', 'meeting', 'family'"
_SUBJECT_TYPES = "'topical', 'geographic', 'genre_form', 'chronological', 'name', 'title'"
_VOCABULARIES = "'lcsh', 'lcgft', 'mesh', 'fast', 'local', 'other'"
_NAME_ROLES = (
    "'author', 'editor', 'translator', 'illustrator', 'narrator', 'transcriber', "
    "'compiler', 'contributor', 'publisher', 'other'"
)
_RECORD_MEDIA_USAGE = "'cover', 'title_page', 'page', 'spine', 'other'"
_ITEM_MEDIA_USAGE = "'binding', 'bookplate', 'inscription', 'condition', 'spine', 'other'"

_AUDIT = """
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    created_by UUID REFERENCES public.users(user_id) ON DELETE SET NULL
"""
_AUDIT_UPDATED = _AUDIT + """,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    updated_by UUID REFERENCES public.users(user_id) ON DELETE SET NULL
"""
_ORG = "organization_id UUID NOT NULL REFERENCES public.organizations(organization_id) ON DELETE CASCADE"

# An identifier stored as a URI ("http://id.loc.gov/authorities/names/n79005614")
# or bare ("n79005614") becomes the bare form.
_LAST_SEGMENT = "NULLIF(regexp_replace(btrim({col}), '^.*/', ''), '')"


def _media_table(name: str, parent: str, parent_col: str, usage: str) -> str:
    return f"""
        CREATE TABLE library.{name} (
            {parent_col} UUID NOT NULL REFERENCES library.{parent}({parent_col}) ON DELETE CASCADE,
            media_id UUID NOT NULL REFERENCES media.media(media_id) ON DELETE CASCADE,
            is_primary BOOLEAN NOT NULL DEFAULT false,
            sort_order INTEGER NOT NULL DEFAULT 0,
            caption_override VARCHAR(500),
            usage_type VARCHAR(50),
            {_AUDIT},
            PRIMARY KEY ({parent_col}, media_id),
            CONSTRAINT check_{name}_usage_type CHECK (usage_type IS NULL OR usage_type IN ({usage}))
        )
    """


# The old tables, children first so each drop leaves no dangling reference.
_OLD_TABLES = (
    "bib_record_constituents", "bib_record_subjects", "bib_items", "bib_holdings", "bib_records",
)


def _has_table(schema: str, table: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table, schema=schema)


def _drop_empty_leftovers() -> None:
    """A database built from the current models: the library tables exist, and
    the collections.bib_* ones beside them were just created empty."""
    bind = op.get_bind()
    for table in _OLD_TABLES:
        if not _has_table("collections", table):
            continue
        rows = bind.execute(sa.text(f"SELECT count(*) FROM collections.{table}")).scalar()
        if rows:
            raise RuntimeError(
                f"collections.{table} holds {rows} rows, but the library tables already exist. "
                "Move the rows into the library schema by hand before upgrading; nothing was changed."
            )
    for table in _OLD_TABLES:
        op.execute(f"DROP TABLE IF EXISTS collections.{table}")


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS library")
    if _has_table("library", "bib_records"):
        _drop_empty_leftovers()
        return

    # ---- move the catalog tables (rows, constraints, indexes, policies) ----
    for table in ("bib_records", "bib_holdings", "bib_items"):
        op.execute(f"ALTER TABLE collections.{table} SET SCHEMA library")

    # ---- the library's own authority files and shelving locations ----
    op.execute(f"""
        CREATE TABLE library.names (
            name_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            {_ORG},
            name_type VARCHAR(20) NOT NULL DEFAULT 'personal',
            heading VARCHAR(500) NOT NULL,
            dates VARCHAR(100),
            variant_forms JSONB,
            lcnaf_id VARCHAR(50),
            viaf_id VARCHAR(50),
            notes TEXT,
            {_AUDIT_UPDATED},
            CONSTRAINT check_library_name_type CHECK (name_type IN ({_NAME_TYPES}))
        )
    """)
    op.execute("CREATE INDEX ix_library_names_org_heading ON library.names (organization_id, heading)")
    op.execute(
        "CREATE UNIQUE INDEX uq_library_names_org_lcnaf ON library.names (organization_id, lcnaf_id) "
        "WHERE lcnaf_id IS NOT NULL"
    )

    op.execute(f"""
        CREATE TABLE library.subjects (
            subject_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            {_ORG},
            heading VARCHAR(1000) NOT NULL,
            subject_type VARCHAR(20) NOT NULL DEFAULT 'topical',
            vocabulary VARCHAR(20) NOT NULL DEFAULT 'lcsh',
            authority_id VARCHAR(100),
            notes TEXT,
            {_AUDIT_UPDATED},
            CONSTRAINT check_library_subject_type CHECK (subject_type IN ({_SUBJECT_TYPES})),
            CONSTRAINT check_library_subject_vocabulary CHECK (vocabulary IN ({_VOCABULARIES}))
        )
    """)
    op.execute("CREATE INDEX ix_library_subjects_org_heading ON library.subjects (organization_id, heading)")
    op.execute(
        "CREATE UNIQUE INDEX uq_library_subjects_org_authority "
        "ON library.subjects (organization_id, vocabulary, authority_id) WHERE authority_id IS NOT NULL"
    )

    op.execute(f"""
        CREATE TABLE library.shelving_locations (
            location_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            {_ORG},
            parent_id UUID REFERENCES library.shelving_locations(location_id) ON DELETE RESTRICT,
            name VARCHAR(255) NOT NULL,
            code VARCHAR(50),
            notes TEXT,
            is_active BOOLEAN NOT NULL DEFAULT true,
            sort_order INTEGER NOT NULL DEFAULT 0,
            {_AUDIT_UPDATED},
            CONSTRAINT check_shelving_location_not_own_parent CHECK (parent_id IS NULL OR parent_id <> location_id)
        )
    """)
    op.execute(
        "CREATE INDEX ix_shelving_locations_org_parent ON library.shelving_locations (organization_id, parent_id)"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_shelving_locations_org_code ON library.shelving_locations (organization_id, code) "
        "WHERE code IS NOT NULL"
    )

    # ---- copy what library records use from Collections, keeping ids ----
    lcnaf = _LAST_SEGMENT.format(col="c.loc_id")
    op.execute(f"""
        INSERT INTO library.names
            (name_id, organization_id, name_type, heading, dates, lcnaf_id, viaf_id, created_at, updated_at)
        SELECT c.constituent_id, c.organization_id,
               CASE c.constituent_type WHEN 'person' THEN 'personal' WHEN 'family' THEN 'family'
                                       ELSE 'corporate' END,
               left(COALESCE(NULLIF(btrim(c.display_name), ''), c.name), 500),
               NULLIF(concat_ws('-', NULLIF(btrim(c.birth_date_display), ''),
                                     NULLIF(btrim(c.death_date_display), '')), ''),
               -- One LC identifier per organization: a second constituent with
               -- the same one keeps its name, without the identifier.
               CASE WHEN row_number() OVER (PARTITION BY c.organization_id, {lcnaf}
                                            ORDER BY c.constituent_id) = 1
                    THEN {lcnaf} END,
               NULLIF(btrim(c.viaf_id), ''),
               now(), now()
        FROM collections.constituents c
        WHERE c.constituent_id IN (SELECT constituent_id FROM collections.bib_record_constituents)
    """)

    lcsh = _LAST_SEGMENT.format(col="s.lcsh_id")
    op.execute(f"""
        INSERT INTO library.subjects
            (subject_id, organization_id, heading, subject_type, vocabulary, authority_id, notes,
             created_at, updated_at)
        SELECT s.authority_id, s.organization_id, s.preferred_term,
               -- Collections' subject types (iconographic, narrative, thematic,
               -- genre, decorative, symbolic) are art-historical; only genre
               -- has a library counterpart.
               CASE WHEN s.subject_type = 'genre' THEN 'genre_form' ELSE 'topical' END,
               CASE WHEN {lcsh} IS NOT NULL THEN 'lcsh' ELSE 'local' END,
               CASE WHEN row_number() OVER (PARTITION BY s.organization_id, {lcsh}
                                            ORDER BY s.authority_id) = 1
                    THEN {lcsh} END,
               s.notes, now(), now()
        FROM collections.subject_authorities s
        WHERE s.authority_id IN (SELECT subject_authority_id FROM collections.bib_record_subjects)
    """)

    op.execute("""
        INSERT INTO library.shelving_locations (location_id, organization_id, name, code, created_at, updated_at)
        SELECT l.location_id, l.organization_id, l.name,
               CASE WHEN count(*) OVER (PARTITION BY l.organization_id, l.code) = 1 THEN l.code END,
               now(), now()
        FROM collections.locations l
        WHERE l.location_id IN (SELECT location_id FROM library.bib_holdings WHERE location_id IS NOT NULL)
    """)

    # ---- holdings shelve at library locations ----
    op.execute("ALTER TABLE library.bib_holdings DROP CONSTRAINT IF EXISTS bib_holdings_location_id_fkey")
    op.execute(
        "ALTER TABLE library.bib_holdings ADD CONSTRAINT bib_holdings_location_id_fkey "
        "FOREIGN KEY (location_id) REFERENCES library.shelving_locations(location_id) ON DELETE SET NULL"
    )

    # ---- items have no link into Collections ----
    op.execute("DROP INDEX IF EXISTS library.ix_bib_items_object")
    op.execute("ALTER TABLE library.bib_items DROP COLUMN IF EXISTS collection_object_id")

    # ---- record links, now to the library's own authorities ----
    op.execute(f"""
        CREATE TABLE library.bib_record_names (
            link_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            {_ORG},
            bib_record_id UUID NOT NULL REFERENCES library.bib_records(bib_record_id) ON DELETE CASCADE,
            name_id UUID NOT NULL REFERENCES library.names(name_id) ON DELETE RESTRICT,
            role VARCHAR(30) NOT NULL DEFAULT 'author',
            display_order INTEGER NOT NULL DEFAULT 0,
            {_AUDIT},
            CONSTRAINT uq_bib_record_names_record_name_role UNIQUE (bib_record_id, name_id, role),
            CONSTRAINT check_bib_record_name_role CHECK (role IN ({_NAME_ROLES}))
        )
    """)
    op.execute("CREATE INDEX ix_bib_record_names_name ON library.bib_record_names (organization_id, name_id)")
    op.execute("""
        INSERT INTO library.bib_record_names
            (link_id, organization_id, bib_record_id, name_id, role, display_order, created_at, created_by)
        SELECT link_id, organization_id, bib_record_id, constituent_id, role, display_order, created_at, created_by
        FROM collections.bib_record_constituents
    """)
    op.execute("DROP TABLE collections.bib_record_constituents")

    op.execute(f"""
        CREATE TABLE library.bib_record_subjects (
            link_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            {_ORG},
            bib_record_id UUID NOT NULL REFERENCES library.bib_records(bib_record_id) ON DELETE CASCADE,
            subject_id UUID NOT NULL REFERENCES library.subjects(subject_id) ON DELETE RESTRICT,
            display_order INTEGER NOT NULL DEFAULT 0,
            {_AUDIT},
            CONSTRAINT uq_bib_record_subjects_record_subject UNIQUE (bib_record_id, subject_id)
        )
    """)
    op.execute(
        "CREATE INDEX ix_bib_record_subjects_subject ON library.bib_record_subjects (organization_id, subject_id)"
    )
    op.execute("""
        INSERT INTO library.bib_record_subjects
            (link_id, organization_id, bib_record_id, subject_id, display_order, created_at, created_by)
        SELECT link_id, organization_id, bib_record_id, subject_authority_id, display_order, created_at, created_by
        FROM collections.bib_record_subjects
    """)
    op.execute("DROP TABLE collections.bib_record_subjects")

    # ---- media, one join table per entity ----
    op.execute(_media_table("bib_record_media", "bib_records", "bib_record_id", _RECORD_MEDIA_USAGE))
    op.execute("CREATE INDEX ix_bib_record_media_media ON library.bib_record_media (media_id)")
    op.execute("CREATE INDEX ix_bib_record_media_primary ON library.bib_record_media (bib_record_id, is_primary)")
    op.execute(_media_table("bib_item_media", "bib_items", "item_id", _ITEM_MEDIA_USAGE))
    op.execute("CREATE INDEX ix_bib_item_media_media ON library.bib_item_media (media_id)")
    op.execute("CREATE INDEX ix_bib_item_media_primary ON library.bib_item_media (item_id, is_primary)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS library.bib_item_media")
    op.execute("DROP TABLE IF EXISTS library.bib_record_media")

    for table in ("bib_records", "bib_holdings", "bib_items"):
        op.execute(f"ALTER TABLE library.{table} SET SCHEMA collections")

    op.execute(f"""
        CREATE TABLE collections.bib_record_constituents (
            link_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            {_ORG},
            bib_record_id UUID NOT NULL REFERENCES collections.bib_records(bib_record_id) ON DELETE CASCADE,
            constituent_id UUID NOT NULL REFERENCES collections.constituents(constituent_id) ON DELETE CASCADE,
            role VARCHAR(30) NOT NULL DEFAULT 'author',
            display_order INTEGER NOT NULL DEFAULT 0,
            {_AUDIT},
            CONSTRAINT uq_bib_record_constituents_record_name_role UNIQUE (bib_record_id, constituent_id, role),
            CONSTRAINT check_bib_record_constituent_role CHECK (role IN ({_NAME_ROLES}))
        )
    """)
    op.execute(
        "CREATE INDEX ix_bib_record_constituents_constituent "
        "ON collections.bib_record_constituents (organization_id, constituent_id)"
    )
    op.execute("""
        INSERT INTO collections.bib_record_constituents
            (link_id, organization_id, bib_record_id, constituent_id, role, display_order, created_at, created_by)
        SELECT n.link_id, n.organization_id, n.bib_record_id, n.name_id, n.role, n.display_order,
               n.created_at, n.created_by
        FROM library.bib_record_names n
        JOIN collections.constituents c
          ON c.constituent_id = n.name_id AND c.organization_id = n.organization_id
    """)

    op.execute(f"""
        CREATE TABLE collections.bib_record_subjects (
            link_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            {_ORG},
            bib_record_id UUID NOT NULL REFERENCES collections.bib_records(bib_record_id) ON DELETE CASCADE,
            subject_authority_id UUID NOT NULL
                REFERENCES collections.subject_authorities(authority_id) ON DELETE CASCADE,
            display_order INTEGER NOT NULL DEFAULT 0,
            {_AUDIT},
            CONSTRAINT uq_bib_record_subjects_record_subject UNIQUE (bib_record_id, subject_authority_id)
        )
    """)
    op.execute(
        "CREATE INDEX ix_bib_record_subjects_subject "
        "ON collections.bib_record_subjects (organization_id, subject_authority_id)"
    )
    op.execute("""
        INSERT INTO collections.bib_record_subjects
            (link_id, organization_id, bib_record_id, subject_authority_id, display_order, created_at, created_by)
        SELECT r.link_id, r.organization_id, r.bib_record_id, r.subject_id, r.display_order,
               r.created_at, r.created_by
        FROM library.bib_record_subjects r
        JOIN collections.subject_authorities s
          ON s.authority_id = r.subject_id AND s.organization_id = r.organization_id
    """)

    op.execute("ALTER TABLE collections.bib_items ADD COLUMN collection_object_id UUID "
               "REFERENCES collections.collection_objects(object_id) ON DELETE SET NULL")
    op.execute("CREATE INDEX ix_bib_items_object ON collections.bib_items (collection_object_id)")

    op.execute("ALTER TABLE collections.bib_holdings DROP CONSTRAINT IF EXISTS bib_holdings_location_id_fkey")
    op.execute("""
        UPDATE collections.bib_holdings h SET location_id = NULL
        WHERE location_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM collections.locations l
                          WHERE l.location_id = h.location_id AND l.organization_id = h.organization_id)
    """)
    op.execute(
        "ALTER TABLE collections.bib_holdings ADD CONSTRAINT bib_holdings_location_id_fkey "
        "FOREIGN KEY (location_id) REFERENCES collections.locations(location_id) ON DELETE SET NULL"
    )

    op.execute("DROP TABLE IF EXISTS library.bib_record_subjects")
    op.execute("DROP TABLE IF EXISTS library.bib_record_names")
    op.execute("DROP TABLE IF EXISTS library.shelving_locations")
    op.execute("DROP TABLE IF EXISTS library.subjects")
    op.execute("DROP TABLE IF EXISTS library.names")
    op.execute("DROP SCHEMA IF EXISTS library")
