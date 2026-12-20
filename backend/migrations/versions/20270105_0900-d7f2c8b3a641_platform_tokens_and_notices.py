"""Platform API tokens, and a notice on an organization

- platform_api_tokens: lets another system call /api/platform/* as one
  platform administrator (services/platform_tokens.py). Belongs to the
  installation, not to an organization, so no row-level security.
- organizations.notice: a line shown across the top of the app to everyone
  in the organization.

Revision ID: d7f2c8b3a641
Revises: c4e9a1d27b58
Create Date: 2027-01-05 09:00:00
"""
from typing import Sequence, Union

from alembic import op

revision: str = "d7f2c8b3a641"
down_revision: Union[str, None] = "c4e9a1d27b58"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # IF NOT EXISTS throughout: on a fresh database the consolidated migration
    # builds every table from the current models, so these may already be there.
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_api_tokens (
            token_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name varchar(120) NOT NULL,
            token_hash varchar(64) NOT NULL UNIQUE,
            user_id uuid NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
            created_at timestamptz NOT NULL DEFAULT now(),
            last_used_at timestamptz,
            revoked_at timestamptz
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_platform_api_tokens_live_name "
        "ON platform_api_tokens (name) WHERE revoked_at IS NULL"
    )
    op.execute("ALTER TABLE organizations ADD COLUMN IF NOT EXISTS notice jsonb")


def downgrade() -> None:
    op.execute("ALTER TABLE organizations DROP COLUMN IF EXISTS notice")
    op.execute("DROP TABLE IF EXISTS platform_api_tokens")
