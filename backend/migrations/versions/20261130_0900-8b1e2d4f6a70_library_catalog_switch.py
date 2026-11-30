"""Discover: a switch for the Library public catalog, off by default

Adds collections.discover_configs.library_catalog_enabled, false for every
existing portal: an organization with the Library app for cataloging does not
publish its catalog until it turns this on.

Revision ID: 8b1e2d4f6a70
Revises: 3c6a1f0e9b52
Create Date: 2026-11-30 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "8b1e2d4f6a70"
down_revision: Union[str, None] = "3c6a1f0e9b52"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column() -> bool:
    # On a fresh database the consolidated migration builds the table from the
    # current models, so the column may already be there.
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.columns WHERE table_schema = 'collections' "
        "AND table_name = 'discover_configs' AND column_name = 'library_catalog_enabled'"
    )).scalar())


def upgrade() -> None:
    if not _has_column():
        op.add_column(
            "discover_configs",
            sa.Column("library_catalog_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            schema="collections",
        )


def downgrade() -> None:
    if _has_column():
        op.drop_column("discover_configs", "library_catalog_enabled", schema="collections")
