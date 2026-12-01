"""Library: the calendar

The days a library is closed, and what that does to due dates.

- library_settings.closed_weekdays: the days of the week the library is
  always closed, as ISO numbers (Monday 1 to Sunday 7), at least one day
  open. Empty, so nothing changes until the library says.
- closures: days it is closed besides, from starts_on to ends_on, once or
  every year.
- loan_policies.closed_day_due: what happens to a loan that would fall due
  on a closed day: next_open_day (existing policies), previous_open_day or
  keep.

Closures use the circulation permissions, which exist already. Row-level
security for the new table comes from seeds/seed_rls_policies.py, run at
every start.

Revision ID: f4c81b2d6a95
Revises: e8b27f4c19d3
Create Date: 2026-12-02 18:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f4c81b2d6a95"
down_revision: Union[str, None] = "e8b27f4c19d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so this may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def _has_constraint(table: str, name: str) -> bool:
    return op.get_bind().execute(
        sa.text("SELECT 1 FROM pg_constraint WHERE conrelid = to_regclass(:t) AND conname = :n"),
        {"t": f"library.{table}", "n": name},
    ).scalar() is not None


def _user_fk(name: str) -> sa.Column:
    return sa.Column(name, sa.UUID(as_uuid=True), sa.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    op.execute(
        "ALTER TABLE library.library_settings "
        "ADD COLUMN IF NOT EXISTS closed_weekdays smallint[] NOT NULL DEFAULT '{}'::smallint[]"
    )
    if not _has_constraint("library_settings", "check_library_settings_closed_weekdays"):
        op.execute(
            "ALTER TABLE library.library_settings ADD CONSTRAINT check_library_settings_closed_weekdays "
            "CHECK (closed_weekdays <@ '{1,2,3,4,5,6,7}'::smallint[] AND cardinality(closed_weekdays) < 7)"
        )

    op.execute(
        "ALTER TABLE library.loan_policies "
        "ADD COLUMN IF NOT EXISTS closed_day_due varchar(20) NOT NULL DEFAULT 'next_open_day'"
    )
    if not _has_constraint("loan_policies", "check_loan_policies_closed_day_due"):
        op.execute(
            "ALTER TABLE library.loan_policies ADD CONSTRAINT check_loan_policies_closed_day_due "
            "CHECK (closed_day_due IN ('next_open_day', 'previous_open_day', 'keep'))"
        )

    if not _exists("closures"):
        op.create_table(
            "closures",
            sa.Column("closure_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            sa.Column(
                "organization_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("starts_on", sa.Date(), nullable=False),
            sa.Column("ends_on", sa.Date(), nullable=False),
            sa.Column("every_year", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            _user_fk("created_by"),
            _user_fk("updated_by"),
            sa.CheckConstraint("ends_on >= starts_on", name="check_closures_dates"),
            sa.CheckConstraint("NOT every_year OR ends_on - starts_on < 365", name="check_closures_every_year"),
            schema="library",
        )
    op.execute("CREATE INDEX IF NOT EXISTS ix_closures_org_starts ON library.closures (organization_id, starts_on)")


def downgrade() -> None:
    # Due dates already moved off closed days stay where they are.
    op.execute("DROP TABLE IF EXISTS library.closures")
    op.execute("ALTER TABLE library.loan_policies DROP COLUMN IF EXISTS closed_day_due")
    op.execute("ALTER TABLE library.library_settings DROP COLUMN IF EXISTS closed_weekdays")
