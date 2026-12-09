"""Interlibrary loan: more for the group, and each library, to decide

- library.ill_settings: whether a search shows each edition by itself.
- library.ill_libraries: how often what a library lends can be renewed and for
  how long, how many requests it sees to at once, and how many things its
  readers may ask for at once.

Revision ID: f37ac82e5d19
Revises: e26f9b71d4c8
Create Date: 2026-12-30 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f37ac82e5d19"
down_revision: Union[str, None] = "e26f9b71d4c8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = {
    "ill_settings": {"editions_apart": "boolean DEFAULT false NOT NULL"},
    "ill_libraries": {
        "max_renewals": "smallint",
        "renewal_days": "smallint",
        "lend_at_once": "smallint",
        "reader_limit": "smallint",
    },
}
CHECKS = {
    "max_renewals": (0, 20),
    "renewal_days": (1, 365),
    "lend_at_once": (1, 500),
    "reader_limit": (1, 100),
}


def upgrade() -> None:
    bind = op.get_bind()
    # On a fresh database the consolidated migration builds every table from
    # the current models, so these may already be there.
    for table, columns in COLUMNS.items():
        for name, kind in columns.items():
            op.execute(f"ALTER TABLE library.{table} ADD COLUMN IF NOT EXISTS {name} {kind}")
    for column, (least, most) in CHECKS.items():
        name = f"check_ill_libraries_{column}"
        if bind.execute(sa.text("SELECT 1 FROM pg_constraint WHERE conname = :n"), {"n": name}).scalar() is None:
            op.execute(f"ALTER TABLE library.ill_libraries ADD CONSTRAINT {name} "
                       f"CHECK ({column} IS NULL OR {column} BETWEEN {least} AND {most})")


def downgrade() -> None:
    for table, columns in COLUMNS.items():
        for name in columns:
            op.execute(f"ALTER TABLE library.{table} DROP COLUMN IF EXISTS {name}")
