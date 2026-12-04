"""Library: brief records made at the loan desk, to be catalogued

- bib_records.needs_cataloging: a record made at the desk for a copy that
  had none (services/library_fast_add.py), hidden from the public catalog
  until it is catalogued and the flag cleared. False for every record
  before this revision.

Revision ID: 2c7a9e4b6d58
Revises: 9b3e5d7f1a24
Create Date: 2026-12-15 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "2c7a9e4b6d58"
down_revision: Union[str, None] = "9b3e5d7f1a24"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so the column may already be there.
    there = op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.columns WHERE table_schema = 'library' "
        "AND table_name = 'bib_records' AND column_name = 'needs_cataloging'"
    )).scalar()
    if not there:
        op.execute("ALTER TABLE library.bib_records ADD COLUMN needs_cataloging boolean NOT NULL DEFAULT false")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_bib_records_needs_cataloging ON library.bib_records (organization_id) "
        "WHERE needs_cataloging"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS library.ix_bib_records_needs_cataloging")
    op.execute("ALTER TABLE library.bib_records DROP COLUMN IF EXISTS needs_cataloging")
