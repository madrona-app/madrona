"""Library: the reading-room sign-in register

A visit is a patron's time in the reading room, from signing in at the desk
to signing out. A patron is signed in once at a time. The reading-room
statistics count visits as User Days and User Hours, with the hand-outs.

Visits use the request permissions (library.circulation.view and .edit),
which exist already. Row-level security for the new table comes from
seeds/seed_rls_policies.py, run at every start.

Revision ID: 8c4f2a91d6e7
Revises: 5d1e8b7a3c20
Create Date: 2026-12-01 21:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "8c4f2a91d6e7"
down_revision: Union[str, None] = "5d1e8b7a3c20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so this may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def _user_fk(name: str) -> sa.Column:
    return sa.Column(name, sa.UUID(as_uuid=True), sa.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    if not _exists("visits"):
        op.create_table(
            "visits",
            sa.Column("visit_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            sa.Column(
                "organization_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column(
                "patron_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("library.patrons.patron_id", ondelete="SET NULL"), nullable=True,
            ),
            sa.Column("signed_in_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            _user_fk("signed_in_by"),
            sa.Column("signed_out_at", sa.DateTime(timezone=True), nullable=True),
            _user_fk("signed_out_by"),
            sa.CheckConstraint("signed_out_at IS NULL OR signed_out_at >= signed_in_at", name="check_visits_signed_out"),
            schema="library",
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_visits_open_patron ON library.visits (patron_id) "
        "WHERE signed_out_at IS NULL AND patron_id IS NOT NULL"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_visits_org_signed_in ON library.visits (organization_id, signed_in_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_visits_patron ON library.visits (patron_id) WHERE patron_id IS NOT NULL")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS library.visits")
