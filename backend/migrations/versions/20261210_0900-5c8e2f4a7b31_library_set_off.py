"""Library: what the library owes a patron back can pay what they owe

- charge_actions.method may be "set_off": a refund and a payment in one
  batch, moving no money, what was owed back to the patron put towards what
  they owe (services/library_fines.py, set_off).

Revision ID: 5c8e2f4a7b31
Revises: 7b2e5d9a4c10
Create Date: 2026-12-10 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

from alembic import op

revision: str = "5c8e2f4a7b31"
down_revision: Union[str, None] = "7b2e5d9a4c10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _replace_check(table: str, name: str, condition: str) -> None:
    op.execute(f"ALTER TABLE library.{table} DROP CONSTRAINT IF EXISTS {name}")
    op.execute(f"ALTER TABLE library.{table} ADD CONSTRAINT {name} CHECK ({condition})")


def upgrade() -> None:
    _replace_check(
        "charge_actions", "check_charge_actions_method",
        "(kind IN ('payment', 'refund') AND method IN ('cash', 'card', 'cheque', 'other', 'set_off')) "
        "OR (NOT kind IN ('payment', 'refund') AND method IS NULL AND reference IS NULL)",
    )


def downgrade() -> None:
    # Before this revision a set-off was recorded as a refund and a payment
    # by some other method: set-offs become that, saying what they were, so
    # what is owed and owed back stays as it is.
    op.execute(
        "UPDATE library.charge_actions SET method = 'other', note = COALESCE(note, 'Set-off') "
        "WHERE method = 'set_off'"
    )
    _replace_check(
        "charge_actions", "check_charge_actions_method",
        "(kind IN ('payment', 'refund') AND method IN ('cash', 'card', 'cheque', 'other')) "
        "OR (NOT kind IN ('payment', 'refund') AND method IS NULL AND reference IS NULL)",
    )
