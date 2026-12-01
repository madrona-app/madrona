"""Library: patron blocks

A block stops a patron placing reading-room requests or being handed
anything while it is in force: from its first day to its last, or until it
is lifted. Lifting keeps it, with who lifted it, when and why. Its reason is
for staff; its message is what the patron is told.

Row-level security for the new table comes from seeds/seed_rls_policies.py,
run at every start, as for the other library tables.

Revision ID: 5d1e8b7a3c20
Revises: 2e0cb3fe7d6d
Create Date: 2026-12-01 18:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "5d1e8b7a3c20"
down_revision: Union[str, None] = "2e0cb3fe7d6d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so this may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def _user_fk(name: str) -> sa.Column:
    return sa.Column(name, sa.UUID(as_uuid=True), sa.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    if not _exists("patron_blocks"):
        op.create_table(
            "patron_blocks",
            sa.Column("block_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            sa.Column(
                "organization_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column(
                "patron_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("library.patrons.patron_id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("message", sa.Text(), nullable=True),
            sa.Column("starts_on", sa.Date(), nullable=False, server_default=sa.text("CURRENT_DATE")),
            sa.Column("ends_on", sa.Date(), nullable=True),
            sa.Column("lifted_at", sa.DateTime(timezone=True), nullable=True),
            _user_fk("lifted_by"),
            sa.Column("lift_reason", sa.String(500), nullable=True),
            _now("created_at"),
            _now("updated_at"),
            _user_fk("created_by"),
            _user_fk("updated_by"),
            sa.CheckConstraint("ends_on IS NULL OR ends_on >= starts_on", name="check_patron_blocks_ends_after_starts"),
            sa.CheckConstraint("lift_reason IS NULL OR lifted_at IS NOT NULL", name="check_patron_blocks_lift_reason"),
            schema="library",
        )
    op.execute("CREATE INDEX IF NOT EXISTS ix_patron_blocks_patron ON library.patron_blocks (patron_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_patron_blocks_org ON library.patron_blocks (organization_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS library.patron_blocks")
