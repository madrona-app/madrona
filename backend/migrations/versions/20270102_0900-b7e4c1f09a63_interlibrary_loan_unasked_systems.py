"""Interlibrary loan: library systems that can't be searched from outside

The ``library-system`` connector definition: whether the system is asked. One
that isn't needs no address.

Revision ID: b7e4c1f09a63
Revises: a0b4d93f6e2a
Create Date: 2027-01-02 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b7e4c1f09a63"
down_revision: Union[str, None] = "a0b4d93f6e2a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# What is changed in the connector definition, as connectors/core/library_system.py
# has it (tests/test_library_system.py checks the two agree).
VERSION, OLD_VERSION = "1.3.0", "1.2.0"
CAPABILITIES: dict = {}
PROPERTIES = {"asked": {"type": "boolean"}}
REQUIRED: list = []
OLD_REQUIRED = ["host", "port", "database"]


def _change(version: str, becomes: str, required: list, **params) -> None:
    op.get_bind().execute(sa.text(f"""
        UPDATE flow.connector_definitions SET
            version = :version,
            config_schema = jsonb_set(
                jsonb_set(config_schema, '{{properties}}', {becomes}), '{{required}}', CAST(:required AS jsonb)),
            updated_at = now()
        WHERE key = 'library-system'
    """), {"version": version, "required": json.dumps(required), **params})


def upgrade() -> None:
    _change(VERSION, "config_schema->'properties' || CAST(:properties AS jsonb)", REQUIRED,
            properties=json.dumps(PROPERTIES))


def downgrade() -> None:
    _change(OLD_VERSION, "(config_schema->'properties') - CAST(:properties AS text[])", OLD_REQUIRED,
            properties=list(PROPERTIES))
