"""Library: tombstones for records that left the public catalog (OAI-PMH)

library.bib_record_tombstones notes every record that was public and was
deleted or hidden, so the OAI-PMH repository can report deletions
("deletedRecord: persistent"). Org isolation by row-level security, seeded
on boot like the other Library tables.

Revision ID: 5d9a7c3e1b84
Revises: 8b1e2d4f6a70
Create Date: 2026-11-30 12:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5d9a7c3e1b84"
down_revision: Union[str, None] = "8b1e2d4f6a70"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists() -> bool:
    # On a fresh database the consolidated migration builds it from the models.
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = 'library' "
        "AND table_name = 'bib_record_tombstones'"
    )).scalar())


def upgrade() -> None:
    if _exists():
        return
    op.create_table(
        "bib_record_tombstones",
        sa.Column("bib_record_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("public.organizations.organization_id", ondelete="CASCADE"), nullable=False),
        sa.Column("record_type", sa.String(20), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="library",
    )
    op.create_index("ix_bib_record_tombstones_org_removed", "bib_record_tombstones",
                    ["organization_id", "removed_at"], schema="library")


def downgrade() -> None:
    if _exists():
        op.drop_table("bib_record_tombstones", schema="library")
