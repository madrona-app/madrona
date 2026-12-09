"""Interlibrary loan: library systems, and the directory of libraries that lend to each other

- The ``library-system`` connector definition: a connection to another
  library's catalog (connectors/core/library_system.py). The values below are
  a frozen copy of its DEFINITION; tests/test_library_system.py checks they
  agree.
- library.ill_libraries: the libraries that lend to each other, each with the
  connection its catalog is searched by.
- library.ill_closures: when one of them, or all, are closed.
- library.ill_library_staff: who works for which.

Revision ID: a41c7e90b2d5
Revises: fea4a326d63f
Create Date: 2026-12-25 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a41c7e90b2d5"
down_revision: Union[str, None] = "fea4a326d63f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TEXT = {"type": ["string", "null"], "maxLength": 255}
_SUBFIELD = {"type": ["string", "null"], "pattern": "^[0-9a-z]?$"}

DEFINITION = {
    "key": "library-system",
    "display_name": "Library system",
    "direction": "source",
    "implementation_key": "app.connectors.core.library_system:LibrarySystemConnector",
    "source_type": "library_system",
    "version": "1.0.0",
    "category": "library",
    "capabilities": {"search": True, "availability": True, "incremental": False, "full_refresh": False},
    "config_schema": {
        "type": "object",
        "properties": {
            "system": {"type": "string", "enum": [
                "koha", "alma", "apollo", "destiny", "evergreen", "libraryworld", "madrona", "opals", "polaris",
                "sierra", "symphony", "verso", "other",
            ]},
            "host": {"type": "string", "minLength": 1, "maxLength": 255},
            "port": {"type": "integer", "minimum": 1, "maximum": 65535},
            "database": {"type": "string", "minLength": 1, "maxLength": 255},
            "tls": {"type": "boolean"},
            "user": _TEXT,
            "password": _TEXT,
            "group": _TEXT,
            "record_syntax": {"type": "string", "enum": ["usmarc", "marcxml", "opac"]},
            "search_style": {"type": "string", "enum": ["each_word", "word_list", "phrase"]},
            "copies": {"type": "string", "enum": ["koha", "alma", "marc", "opac", "custom", "none"]},
            "copy_fields": {
                "type": ["object", "null"],
                "properties": {
                    "tag": {"type": "string", "pattern": "^[0-9A-Za-z]{3}$"},
                    "library": _SUBFIELD, "location": _SUBFIELD, "call_number": _SUBFIELD, "barcode": _SUBFIELD,
                    "type": _SUBFIELD, "due": _SUBFIELD, "status": _SUBFIELD, "note": _SUBFIELD,
                    "available_when": {"type": "array", "items": {"type": "string", "maxLength": 100}, "maxItems": 20},
                },
                "required": ["tag"],
                "additionalProperties": False,
            },
            "seconds": {"type": "integer", "minimum": 2, "maximum": 60},
            "at_once": {"type": "integer", "minimum": 1, "maximum": 20},
        },
        "required": ["host", "port", "database"],
        "additionalProperties": False,
    },
    "default_config": {"system": "other", "port": 210, "database": "Default", "record_syntax": "usmarc",
                       "copies": "marc", "search_style": "each_word"},
}


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so these may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def upgrade() -> None:
    op.get_bind().execute(sa.text("""
        INSERT INTO flow.connector_definitions (
            connector_definition_id, key, display_name, direction, implementation_key, source_type, version,
            capabilities, config_schema, default_config, is_enabled, category, created_at, updated_at
        ) VALUES (
            gen_random_uuid(), :key, :display_name, :direction, :implementation_key, :source_type, :version,
            CAST(:capabilities AS jsonb), CAST(:config_schema AS jsonb), CAST(:default_config AS jsonb), true,
            :category, now(), now()
        )
        ON CONFLICT (key) DO NOTHING
    """), {
        **{k: DEFINITION[k] for k in ("key", "display_name", "direction", "implementation_key", "source_type",
                                      "version", "category")},
        **{k: json.dumps(DEFINITION[k]) for k in ("capabilities", "config_schema", "default_config")},
    })

    if not _exists("ill_libraries"):
        op.execute(
            """
            CREATE TABLE library.ill_libraries (
                library_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
                organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE,
                name varchar(200) NOT NULL,
                code varchar(20) NOT NULL,
                kind varchar(20) DEFAULT 'public' NOT NULL,
                connector_instance_id uuid
                    REFERENCES flow.connector_instances (connector_instance_id) ON DELETE SET NULL,
                branch_codes jsonb DEFAULT '[]' NOT NULL,
                lends boolean DEFAULT true NOT NULL,
                borrows boolean DEFAULT true NOT NULL,
                is_active boolean DEFAULT true NOT NULL,
                contact_name varchar(200),
                email varchar(255),
                phone varchar(50),
                website varchar(500),
                street varchar(300),
                city varchar(120),
                state varchar(60),
                postal_code varchar(20),
                courier_stop varchar(60),
                delivery_note varchar(500),
                hours jsonb DEFAULT '{}' NOT NULL,
                lending_policy text,
                loan_days smallint,
                formats_not_lent jsonb DEFAULT '[]' NOT NULL,
                admin_note text,
                created_at timestamptz DEFAULT now() NOT NULL,
                created_by uuid REFERENCES users (user_id) ON DELETE SET NULL,
                updated_at timestamptz DEFAULT now() NOT NULL,
                updated_by uuid REFERENCES users (user_id) ON DELETE SET NULL,
                CONSTRAINT check_ill_libraries_name CHECK (btrim(name) <> ''),
                CONSTRAINT check_ill_libraries_code CHECK (btrim(code) <> ''),
                CONSTRAINT check_ill_libraries_kind
                    CHECK (kind IN ('public', 'school', 'academic', 'special', 'other')),
                CONSTRAINT check_ill_libraries_loan_days CHECK (loan_days IS NULL OR loan_days BETWEEN 1 AND 365)
            )
            """
        )
    for statement in (
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_ill_libraries_org_code ON library.ill_libraries (organization_id, lower(code))",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_ill_libraries_org_name ON library.ill_libraries (organization_id, lower(name))",
        "CREATE INDEX IF NOT EXISTS ix_ill_libraries_connection ON library.ill_libraries (connector_instance_id)",
    ):
        op.execute(statement)

    if not _exists("ill_closures"):
        op.execute(
            """
            CREATE TABLE library.ill_closures (
                closure_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
                organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE,
                library_id uuid REFERENCES library.ill_libraries (library_id) ON DELETE CASCADE,
                starts_on date NOT NULL,
                ends_on date NOT NULL,
                reason varchar(200),
                created_at timestamptz DEFAULT now() NOT NULL,
                created_by uuid REFERENCES users (user_id) ON DELETE SET NULL,
                CONSTRAINT check_ill_closures_dates CHECK (ends_on >= starts_on)
            )
            """
        )
    op.execute("CREATE INDEX IF NOT EXISTS ix_ill_closures_org_ends ON library.ill_closures (organization_id, ends_on)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_ill_closures_library ON library.ill_closures (library_id)")

    if not _exists("ill_library_staff"):
        op.execute(
            """
            CREATE TABLE library.ill_library_staff (
                staff_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
                organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE,
                library_id uuid NOT NULL REFERENCES library.ill_libraries (library_id) ON DELETE CASCADE,
                user_id uuid NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
                is_manager boolean DEFAULT false NOT NULL,
                created_at timestamptz DEFAULT now() NOT NULL,
                CONSTRAINT uq_ill_library_staff UNIQUE (library_id, user_id)
            )
            """
        )
    op.execute("CREATE INDEX IF NOT EXISTS ix_ill_library_staff_org_user "
               "ON library.ill_library_staff (organization_id, user_id)")


def downgrade() -> None:
    for table in ("ill_library_staff", "ill_closures", "ill_libraries"):
        op.execute(f"DROP TABLE IF EXISTS library.{table}")
    # A connection (and its history) keeps its definition rather than being
    # deleted by a schema downgrade.
    op.execute("""
        DELETE FROM flow.connector_definitions d
        WHERE d.key = 'library-system'
          AND NOT EXISTS (
              SELECT 1 FROM flow.connector_instances i WHERE i.connector_definition_id = d.connector_definition_id
          )
    """)
