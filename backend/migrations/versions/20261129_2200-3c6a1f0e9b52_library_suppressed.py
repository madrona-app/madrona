"""Library: hide records and holdings from the public catalog

Adds library.bib_records.suppressed and library.bib_holdings.suppressed,
false for every existing row: a library's public catalog shows its whole
catalog and hides by exception.

Revision ID: 3c6a1f0e9b52
Revises: 7d03c414d1f7
Create Date: 2026-11-29 22:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "3c6a1f0e9b52"
down_revision: Union[str, None] = "7d03c414d1f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = ("bib_records", "bib_holdings")


def _has_column(table: str, column: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so the column may already be there.
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = 'library' AND table_name = :t AND column_name = :c"
    ), {"t": table, "c": column}).scalar())


def upgrade() -> None:
    for table in _TABLES:
        if not _has_column(table, "suppressed"):
            op.add_column(
                table,
                sa.Column("suppressed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
                schema="library",
            )


def downgrade() -> None:
    for table in _TABLES:
        if _has_column(table, "suppressed"):
            op.drop_column(table, "suppressed", schema="library")
