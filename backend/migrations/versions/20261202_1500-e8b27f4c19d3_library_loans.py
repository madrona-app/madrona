"""Library: loans

A loan is a copy lent to a patron, from check-out until it is checked in,
due by the loan policy the circulation rules chose. One open loan holds a
copy at a time. Patron, copy and policy are cleared (SET NULL) when deleted,
so closed loans stay for the statistics.

Loans use the circulation permissions, which exist already. Row-level
security for the new table comes from seeds/seed_rls_policies.py, run at
every start.

Revision ID: e8b27f4c19d3
Revises: d3a9c51e7f04
Create Date: 2026-12-02 15:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e8b27f4c19d3"
down_revision: Union[str, None] = "d3a9c51e7f04"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so this may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def _user_fk(name: str) -> sa.Column:
    return sa.Column(name, sa.UUID(as_uuid=True), sa.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    if not _exists("loans"):
        op.create_table(
            "loans",
            sa.Column("loan_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            sa.Column(
                "organization_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column("patron_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("library.patrons.patron_id", ondelete="SET NULL"), nullable=True),
            sa.Column("item_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("library.bib_items.item_id", ondelete="SET NULL"), nullable=True),
            sa.Column("loan_policy_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("library.loan_policies.loan_policy_id", ondelete="SET NULL"), nullable=True),
            sa.Column("loaned_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            _user_fk("loaned_by"),
            sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("renewals", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("last_renewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("returned_at", sa.DateTime(timezone=True), nullable=True),
            _user_fk("returned_by"),
            sa.CheckConstraint("due_at > loaned_at", name="check_loans_due_after_loaned"),
            sa.CheckConstraint("returned_at IS NULL OR returned_at >= loaned_at", name="check_loans_returned"),
            sa.CheckConstraint("renewals >= 0", name="check_loans_renewals"),
            schema="library",
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_loans_open_item ON library.loans (item_id) "
        "WHERE returned_at IS NULL AND item_id IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_loans_patron_open ON library.loans (patron_id) "
        "WHERE returned_at IS NULL AND patron_id IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_loans_org_due_open ON library.loans (organization_id, due_at) "
        "WHERE returned_at IS NULL"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_loans_org_loaned ON library.loans (organization_id, loaned_at)")


def downgrade() -> None:
    # Copies open loans hold keep their status: with no loan holding them,
    # staff can set it by hand again.
    op.execute("DROP TABLE IF EXISTS library.loans")
