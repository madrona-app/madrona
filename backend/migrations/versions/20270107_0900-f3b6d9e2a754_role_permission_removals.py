"""Permissions taken away from built-in roles

role_permission_removals: what whoever runs the installation unticked for a
built-in role, so that seeds/seed_roles_and_permissions.py, which runs at every
start, doesn't tick it again. The installation's, not an organization's, so no
row-level security.

Revision ID: f3b6d9e2a754
Revises: d7f2c8b3a641
Create Date: 2027-01-07 09:00:00
"""
from typing import Sequence, Union

from alembic import op

revision: str = "f3b6d9e2a754"
down_revision: Union[str, None] = "d7f2c8b3a641"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # IF NOT EXISTS: on a fresh database the consolidated migration builds every
    # table from the current models, so it may already be there.
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS role_permission_removals (
            role_id uuid NOT NULL REFERENCES roles (role_id) ON DELETE CASCADE,
            permission_id uuid NOT NULL REFERENCES permissions (permission_id) ON DELETE CASCADE,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (role_id, permission_id)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS role_permission_removals")
