"""Library: where loans were lent, renewed and returned, for statistics

- loans.lent_via ("desk" or "self_check") and loans.returned_via (the same,
  empty while out or for a loan declared lost): kept on the loan, so it
  still says so after a self-check machine's account is removed. Filled in
  for existing loans from the machine they name, else the desk.
- library.loan_renewals: each renewal, when, via the desk, a self-check
  machine or the public catalog, by whom or at which machine, and the due
  date it moved from and to. Renewals before this revision were only
  counted on the loan, not dated, so none is made up for them.

Revision ID: 8d3f6a1c2e57
Revises: 5c8e2f4a7b31
Create Date: 2026-12-11 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "8d3f6a1c2e57"
down_revision: Union[str, None] = "5c8e2f4a7b31"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists(table: str, column: str | None = None) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so these may already be there.
    if column is None:
        return op.get_bind().execute(
            sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"},
        ).scalar() is not None
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = 'library' AND table_name = :t AND column_name = :c"
    ), {"t": table, "c": column}).scalar())


def _add_check(table: str, name: str, condition: str) -> None:
    exists = op.get_bind().execute(
        sa.text("SELECT 1 FROM pg_constraint WHERE conrelid = to_regclass(:t) AND conname = :n"),
        {"t": f"library.{table}", "n": name},
    ).scalar()
    if not exists:
        op.execute(f"ALTER TABLE library.{table} ADD CONSTRAINT {name} CHECK ({condition})")


def upgrade() -> None:
    if not _exists("loans", "lent_via"):
        op.execute("ALTER TABLE library.loans ADD COLUMN lent_via varchar(20) NOT NULL DEFAULT 'desk'")
        op.execute("UPDATE library.loans SET lent_via = 'self_check' WHERE lent_at_self_check_id IS NOT NULL")
    if not _exists("loans", "returned_via"):
        op.execute("ALTER TABLE library.loans ADD COLUMN returned_via varchar(20)")
        op.execute(
            "UPDATE library.loans SET returned_via = CASE WHEN returned_at_self_check_id IS NOT NULL "
            "THEN 'self_check' ELSE 'desk' END WHERE returned_at IS NOT NULL AND lost_at IS NULL"
        )
    _add_check("loans", "check_loans_lent_via", "lent_via IN ('desk', 'self_check')")
    _add_check(
        "loans", "check_loans_returned_via",
        "returned_via IS NULL OR (returned_via IN ('desk', 'self_check') AND returned_at IS NOT NULL "
        "AND lost_at IS NULL)",
    )

    if not _exists("loan_renewals"):
        op.create_table(
            "loan_renewals",
            sa.Column("renewal_id", sa.UUID(as_uuid=True), primary_key=True,
                      server_default=sa.text("gen_random_uuid()")),
            sa.Column("organization_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False),
            sa.Column("loan_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("library.loans.loan_id", ondelete="CASCADE"), nullable=False),
            sa.Column("renewed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("via", sa.String(20), nullable=False),
            sa.Column("renewed_by", sa.UUID(as_uuid=True),
                      sa.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True),
            sa.Column("self_check_account_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("library.self_check_accounts.self_check_account_id", ondelete="SET NULL"),
                      nullable=True),
            sa.Column("due_before", sa.DateTime(timezone=True), nullable=False),
            sa.Column("due_after", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("via IN ('desk', 'self_check', 'catalog')", name="check_loan_renewals_via"),
            sa.CheckConstraint(
                "via = 'self_check' OR self_check_account_id IS NULL", name="check_loan_renewals_machine",
            ),
            sa.CheckConstraint("due_after >= due_before", name="check_loan_renewals_due"),
            schema="library",
        )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_loan_renewals_org_renewed ON library.loan_renewals (organization_id, renewed_at)"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_loan_renewals_loan ON library.loan_renewals (loan_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS library.loan_renewals")
    op.execute("ALTER TABLE library.loans DROP CONSTRAINT IF EXISTS check_loans_returned_via")
    op.execute("ALTER TABLE library.loans DROP CONSTRAINT IF EXISTS check_loans_lent_via")
    op.execute("ALTER TABLE library.loans DROP COLUMN IF EXISTS returned_via")
    op.execute("ALTER TABLE library.loans DROP COLUMN IF EXISTS lent_via")
