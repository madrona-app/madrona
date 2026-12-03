"""Library: notices printed as letters for patrons without an email address

- notices.printed_at, notices.printed_by: when a notice that couldn't be
  emailed (status no_address) was printed as a letter, and by whom
  (services/library_notice_letters.py). Empty for every notice before.

Revision ID: 5e8b1d3f7c92
Revises: 2c7a9e4b6d58
Create Date: 2026-12-16 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "5e8b1d3f7c92"
down_revision: Union[str, None] = "2c7a9e4b6d58"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has(column: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so these may already be there.
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = 'library' AND table_name = 'notices' AND column_name = :c"
    ), {"c": column}).scalar())


def upgrade() -> None:
    if not _has("printed_at"):
        op.execute("ALTER TABLE library.notices ADD COLUMN printed_at timestamptz")
    if not _has("printed_by"):
        op.execute(
            "ALTER TABLE library.notices ADD COLUMN printed_by uuid REFERENCES users (user_id) ON DELETE SET NULL"
        )
    exists = op.get_bind().execute(sa.text(
        "SELECT 1 FROM pg_constraint WHERE conrelid = 'library.notices'::regclass AND conname = 'check_notices_printed'"
    )).scalar()
    if not exists:
        op.execute(
            "ALTER TABLE library.notices ADD CONSTRAINT check_notices_printed "
            "CHECK (printed_at IS NULL OR status = 'no_address')"
        )


def downgrade() -> None:
    op.execute("ALTER TABLE library.notices DROP CONSTRAINT IF EXISTS check_notices_printed")
    op.execute("ALTER TABLE library.notices DROP COLUMN IF EXISTS printed_by")
    op.execute("ALTER TABLE library.notices DROP COLUMN IF EXISTS printed_at")
