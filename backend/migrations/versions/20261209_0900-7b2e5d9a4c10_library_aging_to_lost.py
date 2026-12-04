"""Library: loans declared lost automatically, and a notice when one is

- fine_policies.lost_after_days: a loan still out this many days after its
  due day is declared lost automatically (empty: only by staff).
- loans.lost_automatically: declared lost that way, not by staff.
- library_settings.notices_lost: email the patron when a loan is declared
  lost, with what they were charged; notices of kind "lost".

Revision ID: 7b2e5d9a4c10
Revises: 3f8a1c6d2e94
Create Date: 2026-12-09 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "7b2e5d9a4c10"
down_revision: Union[str, None] = "3f8a1c6d2e94"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _add_check(table: str, name: str, condition: str) -> None:
    exists = op.get_bind().execute(
        sa.text("SELECT 1 FROM pg_constraint WHERE conrelid = to_regclass(:t) AND conname = :n"),
        {"t": f"library.{table}", "n": name},
    ).scalar()
    if not exists:
        op.execute(f"ALTER TABLE library.{table} ADD CONSTRAINT {name} CHECK ({condition})")


def _replace_check(table: str, name: str, condition: str) -> None:
    op.execute(f"ALTER TABLE library.{table} DROP CONSTRAINT IF EXISTS {name}")
    op.execute(f"ALTER TABLE library.{table} ADD CONSTRAINT {name} CHECK ({condition})")


def upgrade() -> None:
    op.execute("ALTER TABLE library.fine_policies ADD COLUMN IF NOT EXISTS lost_after_days integer")
    _add_check(
        "fine_policies", "check_fine_policies_lost_after_days",
        "lost_after_days IS NULL OR lost_after_days BETWEEN 1 AND 3650",
    )

    op.execute("ALTER TABLE library.loans ADD COLUMN IF NOT EXISTS lost_automatically boolean NOT NULL DEFAULT false")
    _add_check("loans", "check_loans_lost_automatically", "NOT lost_automatically OR lost_at IS NOT NULL")

    op.execute("ALTER TABLE library.library_settings ADD COLUMN IF NOT EXISTS notices_lost boolean NOT NULL DEFAULT false")
    _replace_check("notices", "check_notices_kind", "kind IN ('hold_ready', 'due_soon', 'overdue', 'lost')")


def downgrade() -> None:
    # Notices before this revision are of three kinds: lost ones go.
    op.execute("DELETE FROM library.notices WHERE kind = 'lost'")
    _replace_check("notices", "check_notices_kind", "kind IN ('hold_ready', 'due_soon', 'overdue')")
    op.execute("ALTER TABLE library.library_settings DROP COLUMN IF EXISTS notices_lost")

    op.execute("ALTER TABLE library.loans DROP CONSTRAINT IF EXISTS check_loans_lost_automatically")
    op.execute("ALTER TABLE library.loans DROP COLUMN IF EXISTS lost_automatically")

    op.execute("ALTER TABLE library.fine_policies DROP CONSTRAINT IF EXISTS check_fine_policies_lost_after_days")
    op.execute("ALTER TABLE library.fine_policies DROP COLUMN IF EXISTS lost_after_days")
