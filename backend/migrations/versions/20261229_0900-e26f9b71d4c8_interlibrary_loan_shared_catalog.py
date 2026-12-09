"""Interlibrary loan: the shared catalog

- library.ill_records: the records of the catalogs that are copied here.
- library.ill_harvests: how the copying of each is getting on.
- library.ill_harvest_files: files of records, until they have been read.
- The ``library-system`` connector definition: how its catalog is copied.

Revision ID: e26f9b71d4c8
Revises: d15e8a60c3b7
Create Date: 2026-12-29 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e26f9b71d4c8"
down_revision: Union[str, None] = "d15e8a60c3b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ORG = "organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE"
_CONNECTION = "REFERENCES flow.connector_instances (connector_instance_id) ON DELETE CASCADE"
TABLES = {
    "ill_harvests": f"""
        connector_instance_id uuid NOT NULL PRIMARY KEY {_CONNECTION},
        {_ORG},
        status varchar(10) DEFAULT 'off' NOT NULL,
        message varchar(500),
        failures smallint DEFAULT 0 NOT NULL,
        next_at timestamptz,
        busy_until timestamptz,
        started_at timestamptz,
        finished_at timestamptz,
        succeeded_at timestamptz,
        read integer DEFAULT 0 NOT NULL,
        left_out integer DEFAULT 0 NOT NULL,
        records integer DEFAULT 0 NOT NULL,
        without_copies integer DEFAULT 0 NOT NULL,
        "full" boolean DEFAULT true NOT NULL,
        generation integer DEFAULT 0 NOT NULL,
        full_at timestamptz,
        token text,
        since timestamptz,
        began timestamptz,
        source varchar(64),
        checked_at timestamptz,
        works boolean,
        check_message varchar(500),
        CONSTRAINT check_ill_harvests_status CHECK (status IN ('off', 'waiting', 'running', 'done', 'failed'))
    """,
    "ill_harvest_files": f"""
        file_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
        {_ORG},
        connector_instance_id uuid NOT NULL {_CONNECTION},
        name varchar(255) NOT NULL,
        whole boolean DEFAULT true NOT NULL,
        position integer DEFAULT 0 NOT NULL,
        data bytea NOT NULL,
        created_at timestamptz DEFAULT now() NOT NULL,
        created_by uuid REFERENCES users (user_id) ON DELETE SET NULL
    """,
    "ill_records": f"""
        record_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
        {_ORG},
        connector_instance_id uuid NOT NULL {_CONNECTION},
        source_id varchar(300) NOT NULL,
        generation integer DEFAULT 0 NOT NULL,
        key varchar(24) NOT NULL,
        plain_title varchar(200) NOT NULL,
        about jsonb NOT NULL,
        copies jsonb DEFAULT '[]' NOT NULL,
        words tsvector NOT NULL,
        CONSTRAINT uq_ill_records_source UNIQUE (connector_instance_id, source_id)
    """,
}
INDEXES = (
    "INDEX IF NOT EXISTS ix_ill_harvests_org ON library.ill_harvests (organization_id)",
    "INDEX IF NOT EXISTS ix_ill_harvest_files_connection ON library.ill_harvest_files (connector_instance_id, created_at)",
    "INDEX IF NOT EXISTS ix_ill_harvest_files_org ON library.ill_harvest_files (organization_id)",
    "INDEX IF NOT EXISTS ix_ill_records_org_key ON library.ill_records (organization_id, key)",
    "INDEX IF NOT EXISTS ix_ill_records_org_title ON library.ill_records (organization_id, plain_title)",
    "INDEX IF NOT EXISTS ix_ill_records_words ON library.ill_records USING gin (words)",
)

# What is added to the connector definition, as connectors/core/library_system.py
# has it (tests/test_library_system.py checks the two agree).
_TEXT = {"type": ["string", "null"], "maxLength": 255}
VERSION, OLD_VERSION = "1.2.0", "1.1.0"
CAPABILITIES = {"shared_catalog": True}
PROPERTIES = {
    "harvest": {"type": "string", "enum": ["none", "oai", "url", "upload"]},
    "harvest_url": {"type": ["string", "null"], "maxLength": 1000},
    "harvest_set": _TEXT,
    "harvest_user": _TEXT,
    "harvest_password": _TEXT,
}


def upgrade() -> None:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so these may already be there.
    for table, columns in TABLES.items():
        op.execute(f"CREATE TABLE IF NOT EXISTS library.{table} ({columns})")
    for index in INDEXES:
        op.execute(f"CREATE {index}")
    op.get_bind().execute(sa.text("""
        UPDATE flow.connector_definitions SET
            version = :version,
            capabilities = capabilities || CAST(:capabilities AS jsonb),
            config_schema = jsonb_set(config_schema, '{properties}',
                                      config_schema->'properties' || CAST(:properties AS jsonb)),
            updated_at = now()
        WHERE key = 'library-system'
    """), {"version": VERSION, "capabilities": json.dumps(CAPABILITIES), "properties": json.dumps(PROPERTIES)})


def downgrade() -> None:
    op.get_bind().execute(sa.text("""
        UPDATE flow.connector_definitions SET
            version = :version,
            capabilities = capabilities - CAST(:capabilities AS text[]),
            config_schema = jsonb_set(config_schema, '{properties}',
                                      (config_schema->'properties') - CAST(:properties AS text[])),
            updated_at = now()
        WHERE key = 'library-system'
    """), {"version": OLD_VERSION, "capabilities": list(CAPABILITIES), "properties": list(PROPERTIES)})
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS library.{table}")
