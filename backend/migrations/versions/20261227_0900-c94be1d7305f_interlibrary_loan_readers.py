"""Interlibrary loan: readers

- library.ill_settings, library.ill_libraries: whether readers have pages of their
  own, may ask for things there, and are emailed about them.
- library.ill_requests: whether their library's system knew a reader's card, and
  when they were last reminded to bring something back.
- The ``library-system`` connector definition: the server a library's cards
  are checked with (SIP2).

Revision ID: c94be1d7305f
Revises: b7d2f04c6a18
Create Date: 2026-12-27 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c94be1d7305f"
down_revision: Union[str, None] = "b7d2f04c6a18"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = {
    "ill_settings": {
        "reader_pages": "boolean DEFAULT false NOT NULL",
        "reader_requests": "varchar(10) DEFAULT 'review' NOT NULL",
        "reader_limit": "smallint DEFAULT 10 NOT NULL",
        "reader_note": "text",
        "email_readers": "boolean DEFAULT true NOT NULL",
    },
    "ill_libraries": {
        "reader_requests": "varchar(10)",
        "email_readers": "boolean",
    },
    "ill_requests": {
        "reader_checked": "boolean DEFAULT false NOT NULL",
        "reader_reminded_on": "date",
    },
}
CHECKS = {
    "check_ill_settings_reader_requests": ("ill_settings", "reader_requests IN ('off', 'review', 'direct')"),
    "check_ill_settings_reader_limit": ("ill_settings", "reader_limit BETWEEN 1 AND 100"),
    "check_ill_libraries_reader_requests": (
        "ill_libraries", "reader_requests IS NULL OR reader_requests IN ('off', 'review', 'direct')"),
}

# What is added to the connector definition, as connectors/core/library_system.py
# has it (tests/test_library_system.py checks the two agree).
_TEXT = {"type": ["string", "null"], "maxLength": 255}
VERSION, OLD_VERSION = "1.1.0", "1.0.0"
CAPABILITIES = {"cards": True}
PROPERTIES = {
    "sip_host": _TEXT,
    "sip_port": {"type": ["integer", "null"], "minimum": 1, "maximum": 65535},
    "sip_tls": {"type": "boolean"},
    "sip_user": _TEXT,
    "sip_password": _TEXT,
    "sip_location": _TEXT,
    "sip_institution": _TEXT,
}


def upgrade() -> None:
    bind = op.get_bind()
    # On a fresh database the consolidated migration builds every table from
    # the current models, so these may already be there.
    for table, columns in COLUMNS.items():
        for name, kind in columns.items():
            op.execute(f"ALTER TABLE library.{table} ADD COLUMN IF NOT EXISTS {name} {kind}")
    for name, (table, check) in CHECKS.items():
        if bind.execute(sa.text("SELECT 1 FROM pg_constraint WHERE conname = :n"), {"n": name}).scalar() is None:
            op.execute(f"ALTER TABLE library.{table} ADD CONSTRAINT {name} CHECK ({check})")
    bind.execute(sa.text("""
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
    for table, columns in COLUMNS.items():
        for name in columns:
            op.execute(f"ALTER TABLE library.{table} DROP COLUMN IF EXISTS {name}")
