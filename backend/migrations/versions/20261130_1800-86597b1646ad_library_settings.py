"""Library: settings, starting with the library's MARC organization code

library.library_settings holds what the library says about itself, one row
per organization. Its first setting is the MARC organization code (or ISIL),
which exported and harvested MARC uses to name the library as holder of its
copies (852 $a, $5), owner of the record number (001/003) and the agency that
created or changed a record (040). Org isolation by row-level security,
seeded on boot like the other Library tables.

Revision ID: 86597b1646ad
Revises: 98b40be89e09
Create Date: 2026-11-30 18:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "86597b1646ad"
down_revision: Union[str, None] = "98b40be89e09"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# models.library.MARC_ORG_CODE_PATTERN as of this migration.
_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9:/-]{0,15}$"


def _exists() -> bool:
    # On a fresh database the consolidated migration builds it from the models.
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = 'library' AND table_name = 'library_settings'"
    )).scalar())


def upgrade() -> None:
    if _exists():
        return
    op.create_table(
        "library_settings",
        sa.Column("organization_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("public.organizations.organization_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("marc_org_code", sa.String(16), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("public.users.user_id", ondelete="SET NULL"), nullable=True),
        sa.CheckConstraint(f"marc_org_code IS NULL OR marc_org_code ~ '{_PATTERN}'",
                           name="check_library_settings_marc_org_code"),
        schema="library",
    )


def downgrade() -> None:
    # The trigger that moves record datestamps when the code changes is
    # seeded on boot; it goes with the table.
    op.execute("DROP TABLE IF EXISTS library.library_settings")
