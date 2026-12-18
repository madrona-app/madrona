"""Madrona's own error log

- app_errors: one row per error in the API, a worker's task, or a browser,
  kept ERROR_LOG_RETENTION_DAYS (services/error_log.py). Platform-level,
  read by platform admins, so no row-level security.

Revision ID: c4e9a1d27b58
Revises: b7e4c1f09a63
Create Date: 2027-01-03 09:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c4e9a1d27b58"
down_revision: Union[str, None] = "b7e4c1f09a63"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so it may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"public.{table}"}).scalar() is not None


def upgrade() -> None:
    if not _exists("app_errors"):
        op.execute(
            """
            CREATE TABLE app_errors (
                id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                occurred_at timestamptz NOT NULL DEFAULT now(),
                source varchar(16) NOT NULL,
                kind varchar(120) NOT NULL,
                location varchar(300),
                route varchar(300),
                method varchar(10),
                message text,
                stack text,
                release varchar(80),
                request_id varchar(64),
                user_agent varchar(300),
                organization_id uuid REFERENCES organizations (organization_id) ON DELETE CASCADE,
                user_id uuid REFERENCES users (user_id) ON DELETE SET NULL,
                fingerprint varchar(32) NOT NULL,
                alerted boolean NOT NULL DEFAULT false,
                CONSTRAINT check_app_errors_source CHECK (source IN ('api', 'worker', 'browser'))
            )
            """
        )
    op.execute("CREATE INDEX IF NOT EXISTS ix_app_errors_occurred_at ON app_errors (occurred_at)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_app_errors_fingerprint_occurred_at ON app_errors (fingerprint, occurred_at)"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_app_errors_organization_id ON app_errors (organization_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS app_errors")
