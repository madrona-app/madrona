"""Interlibrary loan: libraries outside the group

- The ``ill-system`` connector definition: another interlibrary loan system,
  that loans are passed to or come from (connectors/core/ill_system.py). The
  values below are a frozen copy of its DEFINITION; tests/test_ill_outside.py
  checks they agree.
- library.ill_libraries: whether a library is outside the group, the system it is
  reached through, and the symbol other systems know it by.
- library.ill_requests: what is known of a request in the other system.
- library.ill_system_messages: what other systems are told.
- library.ill_settings: how long a library outside the group has to answer.

Revision ID: d15e8a60c3b7
Revises: c94be1d7305f
Create Date: 2026-12-28 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d15e8a60c3b7"
down_revision: Union[str, None] = "c94be1d7305f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TEXT = {"type": ["string", "null"], "maxLength": 255}

DEFINITION = {
    "key": "ill-system",
    "display_name": "Interlibrary loan system",
    "direction": "source",
    "implementation_key": "app.connectors.core.ill_system:IllSystemConnector",
    "source_type": "ill_system",
    "version": "1.0.0",
    "category": "library",
    "capabilities": {"requests": True, "incremental": False, "full_refresh": False},
    "config_schema": {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["iso18626", "illiad", "openurl"]},
            "url": {"type": "string", "minLength": 1, "maxLength": 1000},
            "symbol": {"type": ["string", "null"], "maxLength": 100},
            "user": _TEXT,
            "password": _TEXT,
            "api_key": _TEXT,
        },
        "required": ["kind", "url"],
        "additionalProperties": False,
    },
    "default_config": {"kind": "iso18626"},
}

_SYSTEM = "uuid REFERENCES flow.connector_instances (connector_instance_id)"
COLUMNS = {
    "ill_libraries": {
        "outside": "boolean DEFAULT false NOT NULL",
        "system_id": f"{_SYSTEM} ON DELETE SET NULL",
        "symbol": "varchar(100)",
    },
    "ill_requests": {
        "outside_id": "varchar(255)",
        "outside_status": "varchar(100)",
        "outside_as": "varchar(100)",
    },
    "ill_settings": {
        "outside_days": "smallint DEFAULT 10 NOT NULL",
    },
}
MESSAGES = f"""
    message_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE,
    request_id uuid NOT NULL REFERENCES library.ill_requests (request_id) ON DELETE CASCADE,
    connector_instance_id {_SYSTEM} ON DELETE CASCADE NOT NULL,
    library_id uuid NOT NULL REFERENCES library.ill_libraries (library_id) ON DELETE CASCADE,
    what varchar(30) NOT NULL,
    body text NOT NULL,
    status varchar(10) DEFAULT 'waiting' NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    tries smallint DEFAULT 0 NOT NULL,
    next_try_at timestamptz DEFAULT now() NOT NULL,
    sent_at timestamptz,
    error varchar(500),
    CONSTRAINT check_ill_system_messages_status CHECK (status IN ('waiting', 'sent', 'failed', 'dropped'))
"""
INDEXES = (
    "UNIQUE INDEX IF NOT EXISTS uq_ill_libraries_org_symbol ON library.ill_libraries (organization_id, lower(symbol))",
    "INDEX IF NOT EXISTS ix_ill_libraries_system ON library.ill_libraries (system_id)",
    "INDEX IF NOT EXISTS ix_ill_requests_outside ON library.ill_requests (borrower_id, outside_id) "
    "WHERE outside_id IS NOT NULL",
    "INDEX IF NOT EXISTS ix_ill_system_messages_request ON library.ill_system_messages (request_id, created_at)",
    "INDEX IF NOT EXISTS ix_ill_system_messages_waiting ON library.ill_system_messages (organization_id, next_try_at) "
    "WHERE status = 'waiting'",
)


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("""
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
    # On a fresh database the consolidated migration builds every table from
    # the current models, so these may already be there.
    for table, columns in COLUMNS.items():
        for name, kind in columns.items():
            op.execute(f"ALTER TABLE library.{table} ADD COLUMN IF NOT EXISTS {name} {kind}")
    op.execute(f"CREATE TABLE IF NOT EXISTS library.ill_system_messages ({MESSAGES})")
    for index in INDEXES:
        op.execute(f"CREATE {index}")
    if bind.execute(sa.text(
        "SELECT 1 FROM pg_constraint WHERE conname = 'check_ill_settings_outside_days'")).scalar() is None:
        op.execute("ALTER TABLE library.ill_settings ADD CONSTRAINT check_ill_settings_outside_days "
                   "CHECK (outside_days BETWEEN 1 AND 30)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS library.ill_system_messages")
    for table, columns in COLUMNS.items():
        for name in columns:
            op.execute(f"ALTER TABLE library.{table} DROP COLUMN IF EXISTS {name}")
    # A connection keeps its definition rather than being deleted by a schema
    # downgrade.
    op.execute("""
        DELETE FROM flow.connector_definitions d
        WHERE d.key = 'ill-system'
          AND NOT EXISTS (
              SELECT 1 FROM flow.connector_instances i WHERE i.connector_definition_id = d.connector_definition_id
          )
    """)
