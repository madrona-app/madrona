"""Library: whether a patron category belongs to the library

A patron category is associated when its patrons belong to the library or its
parent organization (staff, students, members). Reading-room statistics
count them as internal users and everyone else as external, as the
SAA/ACRL-RBMS standard's User Association measure does. Existing categories
start as not associated.

Revision ID: 2e0cb3fe7d6d
Revises: 0a375b950cf5
Create Date: 2026-12-01 15:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

from alembic import op

revision: str = "2e0cb3fe7d6d"
down_revision: Union[str, None] = "0a375b950cf5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # On a fresh database the consolidated migration builds the table from the
    # current model, column and all.
    op.execute(
        "ALTER TABLE library.patron_categories ADD COLUMN IF NOT EXISTS associated boolean NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE library.patron_categories DROP COLUMN IF EXISTS associated")
