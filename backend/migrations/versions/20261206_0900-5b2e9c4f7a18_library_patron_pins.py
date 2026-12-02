"""Library: patron PINs

A patron could sign in to the public catalog only with a link sent to their
email, and had nothing to type at a self-check machine. They can now have a
PIN, kept as a hash:

- patrons.pin_hash and pin_set_at: the PIN and when it was set; both or
  neither.
- patrons.pin_failures and pin_locked_until: wrong PINs in a row, and the
  lock they lead to.
- library_settings.catalog_pins_enabled: patrons may sign in to the catalog
  with their card number and PIN, and choose their PIN there. Off.

No patron has a PIN until staff set one or the library lets patrons choose.

Revision ID: 5b2e9c4f7a18
Revises: d08dc3870ee7
Create Date: 2026-12-06 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "5b2e9c4f7a18"
down_revision: Union[str, None] = "d08dc3870ee7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _add_check(table: str, name: str, condition: str) -> None:
    exists = op.get_bind().execute(
        sa.text("SELECT 1 FROM pg_constraint WHERE conrelid = to_regclass(:t) AND conname = :n"),
        {"t": f"library.{table}", "n": name},
    ).scalar()
    if not exists:
        op.execute(f"ALTER TABLE library.{table} ADD CONSTRAINT {name} CHECK ({condition})")


def upgrade() -> None:
    patrons = "library.patrons"
    op.execute(f"ALTER TABLE {patrons} ADD COLUMN IF NOT EXISTS pin_hash varchar(100)")
    op.execute(f"ALTER TABLE {patrons} ADD COLUMN IF NOT EXISTS pin_set_at timestamp with time zone")
    op.execute(f"ALTER TABLE {patrons} ADD COLUMN IF NOT EXISTS pin_failures smallint NOT NULL DEFAULT 0")
    op.execute(f"ALTER TABLE {patrons} ADD COLUMN IF NOT EXISTS pin_locked_until timestamp with time zone")
    _add_check("patrons", "check_patrons_pin_set_at", "(pin_hash IS NULL) = (pin_set_at IS NULL)")
    _add_check("patrons", "check_patrons_pin_failures", "pin_failures >= 0")
    op.execute(
        "ALTER TABLE library.library_settings "
        "ADD COLUMN IF NOT EXISTS catalog_pins_enabled boolean NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE library.library_settings DROP COLUMN IF EXISTS catalog_pins_enabled")
    patrons = "library.patrons"
    op.execute(f"ALTER TABLE {patrons} DROP CONSTRAINT IF EXISTS check_patrons_pin_failures")
    op.execute(f"ALTER TABLE {patrons} DROP CONSTRAINT IF EXISTS check_patrons_pin_set_at")
    for column in ("pin_locked_until", "pin_failures", "pin_set_at", "pin_hash"):
        op.execute(f"ALTER TABLE {patrons} DROP COLUMN IF EXISTS {column}")
