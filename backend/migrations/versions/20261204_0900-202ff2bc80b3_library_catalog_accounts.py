"""Library: patron accounts in the public catalog

Patrons signed in to the public catalog could only request copies for the
reading room. Signing in is now its own setting, and what they may do there
is three:

- library_settings.catalog_accounts_enabled: patrons may sign in and see
  their loans, holds and requests. On where the library already took
  requests from its catalog, so those patrons can still sign in.
- library_settings.catalog_renewals_enabled: they may renew loans there.
- library_settings.catalog_holds_enabled: they may place and cancel holds.

catalog_requests_enabled stays, for requests, and now needs accounts on.

Revision ID: 202ff2bc80b3
Revises: a3e7c95d1f48
Create Date: 2026-12-04 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

from alembic import op

revision: str = "202ff2bc80b3"
down_revision: Union[str, None] = "a3e7c95d1f48"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = ("catalog_accounts_enabled", "catalog_renewals_enabled", "catalog_holds_enabled")


def upgrade() -> None:
    for column in _COLUMNS:
        op.execute(
            f"ALTER TABLE library.library_settings ADD COLUMN IF NOT EXISTS {column} boolean NOT NULL DEFAULT false"
        )
    op.execute(
        "UPDATE library.library_settings SET catalog_accounts_enabled = true "
        "WHERE catalog_requests_enabled AND NOT catalog_accounts_enabled"
    )


def downgrade() -> None:
    for column in reversed(_COLUMNS):
        op.execute(f"ALTER TABLE library.library_settings DROP COLUMN IF EXISTS {column}")
