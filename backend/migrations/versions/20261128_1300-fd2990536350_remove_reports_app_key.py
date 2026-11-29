"""remove_reports_app_key

Revision ID: fd2990536350
Revises: 7d56f4197060
Create Date: 2026-11-28 13:00:00.000000

Stops treating "reports" as an application key.

Reports was never an application. There is no row in ``applications``, so no
organization could enable it. The key appeared only in the hard-coded lists
of per-app role overrides and SSO default roles. Reporting itself, meaning the
``reports.*`` permissions, the ``reports`` schema and the Bridge Reports page,
is unaffected.

This migration removes data stored under the dead key:
- per-app role overrides (``app_role_assignments``),
- app-specific role labels (``org_role_labels``),
- the "reports" entry in SSO ``default_app_roles``.

None of these ever changed anyone's access: per-app overrides are not read
when authorizing, and nothing is served under a "reports" app.

The downgrade is a no-op. The removed rows cannot be reconstructed, and the
key they referred to granted nothing.

# MADRONA_MIGRATION_STRATEGY: owner
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "fd2990536350"
down_revision: Union[str, None] = "7d56f4197060"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("DELETE FROM app_role_assignments WHERE app_key = 'reports'"))
    conn.execute(sa.text("DELETE FROM org_role_labels WHERE app_key = 'reports'"))
    conn.execute(sa.text("""
        UPDATE sso_configurations
        SET default_app_roles = default_app_roles - 'reports'
        WHERE default_app_roles ? 'reports'
    """))


def downgrade() -> None:
    pass
