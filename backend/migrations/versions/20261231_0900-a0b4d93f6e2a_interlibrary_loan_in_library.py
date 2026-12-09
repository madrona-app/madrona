"""Interlibrary loan, in the Library app

Its tables are in the ``library`` schema. The migrations that make them put
them there; a database made while they still put them in ``flow`` has them
moved.

Revision ID: a0b4d93f6e2a
Revises: f37ac82e5d19
Create Date: 2026-12-31 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a0b4d93f6e2a"
down_revision: Union[str, None] = "f37ac82e5d19"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = (
    "ill_attempts", "ill_closures", "ill_events", "ill_harvest_files", "ill_harvests", "ill_lender_preferences",
    "ill_libraries", "ill_library_staff", "ill_messages", "ill_records", "ill_requests", "ill_settings",
    "ill_system_messages",
)


def upgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(sa.text("SELECT to_regclass(:t)"), {"t": f"flow.{table}"}).scalar() is not None:
            op.execute(f"ALTER TABLE flow.{table} SET SCHEMA library")


def downgrade() -> None:
    # The migrations before this one work in ``library`` too.
    pass
