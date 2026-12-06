"""Library: the log of staff shown patrons' details

- library.patron_reads: who among staff was shown whose details, what of
  them, and on what day of the library's, with how many times that day
  (services/library_reads.py).
- library_settings.patron_reads_kept_days: how long the log keeps a day;
  365 unless the library says, empty for good.

Revision ID: 2ec92222b8ff
Revises: 0ca14b2167a9
Create Date: 2026-12-19 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "2ec92222b8ff"
down_revision: Union[str, None] = "0ca14b2167a9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_WHAT = (
    "('record', 'list', 'loans', 'holds', 'requests', 'charges', 'notices', 'visits', 'blocks', 'sharing', "
    "'history', 'reports', 'reads')"
)


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so it may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def _has_column(table: str, column: str) -> bool:
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = 'library' AND table_name = :t AND column_name = :c"
    ), {"t": table, "c": column}).scalar())


def _has_constraint(table: str, name: str) -> bool:
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM pg_constraint WHERE conrelid = to_regclass(:t) AND conname = :n"
    ), {"t": f"library.{table}", "n": name}).scalar())


def upgrade() -> None:
    if not _exists("patron_reads"):
        op.execute(
            f"""
            CREATE TABLE library.patron_reads (
                read_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
                organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE,
                patron_id uuid REFERENCES library.patrons (patron_id) ON DELETE SET NULL,
                user_id uuid REFERENCES users (user_id) ON DELETE SET NULL,
                day date NOT NULL,
                what varchar(20) NOT NULL,
                times integer DEFAULT 1 NOT NULL,
                CONSTRAINT check_patron_reads_what CHECK (what IN {_WHAT}),
                CONSTRAINT check_patron_reads_times CHECK (times >= 1)
            )
            """
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_patron_reads_day ON library.patron_reads (patron_id, user_id, day, what)"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_patron_reads_org_day ON library.patron_reads (organization_id, day DESC)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_patron_reads_user "
        "ON library.patron_reads (user_id, day DESC) WHERE user_id IS NOT NULL"
    )

    if not _has_column("library_settings", "patron_reads_kept_days"):
        op.execute(
            "ALTER TABLE library.library_settings ADD COLUMN patron_reads_kept_days smallint DEFAULT 365"
        )
    if not _has_constraint("library_settings", "check_library_settings_patron_reads_kept_days"):
        op.execute(
            "ALTER TABLE library.library_settings ADD CONSTRAINT check_library_settings_patron_reads_kept_days "
            "CHECK (patron_reads_kept_days IS NULL OR patron_reads_kept_days BETWEEN 1 AND 3650)"
        )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE library.library_settings DROP CONSTRAINT IF EXISTS check_library_settings_patron_reads_kept_days"
    )
    op.execute("ALTER TABLE library.library_settings DROP COLUMN IF EXISTS patron_reads_kept_days")
    op.execute("DROP TABLE IF EXISTS library.patron_reads")
