"""Library: when a record was last looked up for a cover by ISBN

- library.cover_checks: a record's last cover lookup that found nothing
  (services/library_covers.py), so it isn't asked about again for a while.
  Kept apart from the record: the lookup is neither in the record's
  history nor a change that moves its harvesting datestamp.

Revision ID: 9b3e5d7f1a24
Revises: 6a9d2c4e8f13
Create Date: 2026-12-14 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "9b3e5d7f1a24"
down_revision: Union[str, None] = "6a9d2c4e8f13"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so it may already be there.
    exists = op.get_bind().execute(sa.text("SELECT to_regclass('library.cover_checks')")).scalar()
    if exists is None:
        op.create_table(
            "cover_checks",
            sa.Column("bib_record_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("library.bib_records.bib_record_id", ondelete="CASCADE"), primary_key=True),
            sa.Column("organization_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False),
            sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
            schema="library",
        )
    op.execute("CREATE INDEX IF NOT EXISTS ix_cover_checks_org ON library.cover_checks (organization_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS library.cover_checks")
