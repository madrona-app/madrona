"""Library: saved reports

- library.saved_reports: one of the library's ready-made reports with its
  options and the library's view of it (columns, order, sort, filters),
  saved under a name to run again (services/library_report_views.py).

Revision ID: 62295930a729
Revises: ccdf6fe5ff76
Create Date: 2026-12-21 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "62295930a729"
down_revision: Union[str, None] = "ccdf6fe5ff76"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PERIODS = "('this_month', 'last_month', 'this_year', 'last_year', 'last_30_days', 'last_12_months', 'dates')"


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so it may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def upgrade() -> None:
    if not _exists("saved_reports"):
        op.execute(
            f"""
            CREATE TABLE library.saved_reports (
                saved_report_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
                organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE,
                name varchar(120) NOT NULL,
                report_key varchar(40) NOT NULL,
                period varchar(20),
                start_on date,
                end_on date,
                location_id uuid REFERENCES library.shelving_locations (location_id),
                min_days smallint,
                kinds varchar(20)[] DEFAULT '{{}}'::varchar[] NOT NULL,
                columns varchar(60)[] DEFAULT '{{}}'::varchar[] NOT NULL,
                sort varchar(60),
                descending boolean DEFAULT false NOT NULL,
                filters jsonb DEFAULT '[]'::jsonb NOT NULL,
                created_at timestamptz DEFAULT now() NOT NULL,
                created_by uuid REFERENCES users (user_id) ON DELETE SET NULL,
                updated_at timestamptz DEFAULT now() NOT NULL,
                updated_by uuid REFERENCES users (user_id) ON DELETE SET NULL,
                CONSTRAINT check_saved_reports_name CHECK (btrim(name) <> ''),
                CONSTRAINT check_saved_reports_period CHECK (period IS NULL OR period IN {_PERIODS}),
                CONSTRAINT check_saved_reports_dates CHECK (
                    CASE WHEN period = 'dates' THEN start_on IS NOT NULL AND end_on IS NOT NULL
                    ELSE start_on IS NULL AND end_on IS NULL END
                ),
                CONSTRAINT check_saved_reports_order CHECK (start_on IS NULL OR start_on <= end_on),
                CONSTRAINT check_saved_reports_min_days CHECK (min_days IS NULL OR min_days BETWEEN 1 AND 3650)
            )
            """
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_saved_reports_name ON library.saved_reports (organization_id, lower(name))"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_saved_reports_location "
        "ON library.saved_reports (location_id) WHERE location_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS library.saved_reports")
