"""Library: fines and charges

What patrons owe the library, and what brings it down.

- fine_policies: what a loan is fined while overdue, named and reused: so
  much a day or an hour, a grace period, a maximum per loan, and whether
  closed days count.
- loan_policies.fine_policy_id: the fine policy a loan policy fines by;
  empty for every existing policy, so nothing is fined until the library
  says so.
- charges: money a patron owes, an overdue fine (once per loan and due
  date) or a charge staff add; amount and what is still outstanding.
- charge_actions: payments, waivers and cancellations, each bringing one
  charge down; one over several charges shares a batch_id.
- library_settings.currency (USD until the library says otherwise) and
  fines_limit (empty: what a patron owes never stops them).

Fines use the circulation permissions, which exist already. Row-level
security for the new tables comes from seeds/seed_rls_policies.py, run at
every start.

Revision ID: d08dc3870ee7
Revises: c0938bef52f2
Create Date: 2026-12-05 10:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d08dc3870ee7"
down_revision: Union[str, None] = "c0938bef52f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MONEY = sa.Numeric(10, 2)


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


def _org() -> sa.Column:
    return sa.Column(
        "organization_id", sa.UUID(as_uuid=True),
        sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False,
    )


def _user(name: str) -> sa.Column:
    return sa.Column(name, sa.UUID(as_uuid=True), sa.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)


def _set_null(name: str, target: str) -> sa.Column:
    return sa.Column(name, sa.UUID(as_uuid=True), sa.ForeignKey(target, ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    if not _exists("fine_policies"):
        op.create_table(
            "fine_policies",
            sa.Column(
                "fine_policy_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()"),
            ),
            _org(),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("overdue_fine", MONEY, nullable=False),
            sa.Column("overdue_fine_unit", sa.String(10), nullable=False, server_default=sa.text("'day'")),
            sa.Column("grace_period", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("max_overdue_fine", MONEY, nullable=True),
            sa.Column("count_closed_days", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            _user("created_by"),
            _user("updated_by"),
            sa.CheckConstraint("overdue_fine > 0", name="check_fine_policies_overdue_fine"),
            sa.CheckConstraint("overdue_fine_unit IN ('day', 'hour')", name="check_fine_policies_unit"),
            sa.CheckConstraint("grace_period BETWEEN 0 AND 1000", name="check_fine_policies_grace_period"),
            sa.CheckConstraint(
                "max_overdue_fine IS NULL OR max_overdue_fine > 0", name="check_fine_policies_max_overdue_fine",
            ),
            schema="library",
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_fine_policies_org_name "
        "ON library.fine_policies (organization_id, lower(name))"
    )

    if not _exists("loan_policies", "fine_policy_id"):
        # No ON DELETE: a fine policy a loan policy names can't be deleted;
        # the check waits for the end of the statement, so deleting an
        # organization takes both together.
        op.add_column(
            "loan_policies",
            sa.Column(
                "fine_policy_id", sa.UUID(as_uuid=True), sa.ForeignKey("library.fine_policies.fine_policy_id"),
                nullable=True,
            ),
            schema="library",
        )

    settings = "library.library_settings"
    op.execute(f"ALTER TABLE {settings} ADD COLUMN IF NOT EXISTS currency varchar(3) NOT NULL DEFAULT 'USD'")
    op.execute(f"ALTER TABLE {settings} ADD COLUMN IF NOT EXISTS fines_limit numeric(10, 2)")
    _add_check("library_settings", "check_library_settings_currency", "currency ~ '^[A-Z]{3}$'")
    _add_check(
        "library_settings", "check_library_settings_fines_limit", "fines_limit IS NULL OR fines_limit > 0",
    )

    if not _exists("charges"):
        op.create_table(
            "charges",
            sa.Column(
                "charge_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()"),
            ),
            _org(),
            _set_null("patron_id", "library.patrons.patron_id"),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("amount", MONEY, nullable=False),
            sa.Column("outstanding", MONEY, nullable=False),
            _set_null("loan_id", "library.loans.loan_id"),
            _set_null("item_id", "library.bib_items.item_id"),
            sa.Column("title", sa.Text(), nullable=True),
            sa.Column("item_label", sa.Text(), nullable=True),
            sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("overdue_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("overdue_units", sa.Integer(), nullable=True),
            sa.Column("overdue_unit", sa.String(10), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            _user("created_by"),
            sa.CheckConstraint("kind IN ('overdue', 'manual')", name="check_charges_kind"),
            sa.CheckConstraint("amount > 0", name="check_charges_amount"),
            sa.CheckConstraint("outstanding >= 0 AND outstanding <= amount", name="check_charges_outstanding"),
            sa.CheckConstraint(
                "(kind = 'overdue' AND due_at IS NOT NULL AND overdue_until > due_at AND overdue_units >= 1 AND "
                "overdue_unit IN ('day', 'hour')) OR "
                "(kind <> 'overdue' AND due_at IS NULL AND overdue_until IS NULL AND overdue_units IS NULL "
                "AND overdue_unit IS NULL)",
                name="check_charges_overdue",
            ),
            schema="library",
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_charges_overdue ON library.charges (loan_id, due_at) "
        "WHERE kind = 'overdue' AND loan_id IS NOT NULL"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_charges_org_created ON library.charges (organization_id, created_at)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_charges_patron ON library.charges (patron_id) WHERE patron_id IS NOT NULL"
    )

    if not _exists("charge_actions"):
        op.create_table(
            "charge_actions",
            sa.Column(
                "action_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()"),
            ),
            _org(),
            sa.Column(
                "charge_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("library.charges.charge_id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("amount", MONEY, nullable=False),
            sa.Column("method", sa.String(20), nullable=True),
            sa.Column("reference", sa.String(200), nullable=True),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("batch_id", sa.UUID(as_uuid=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            _user("created_by"),
            sa.CheckConstraint(
                "kind IN ('payment', 'waiver', 'cancellation')", name="check_charge_actions_kind",
            ),
            sa.CheckConstraint("amount > 0", name="check_charge_actions_amount"),
            sa.CheckConstraint(
                "(kind = 'payment' AND method IN ('cash', 'card', 'cheque', 'other')) "
                "OR (kind <> 'payment' AND method IS NULL AND reference IS NULL)",
                name="check_charge_actions_method",
            ),
            sa.CheckConstraint("kind = 'payment' OR note IS NOT NULL", name="check_charge_actions_note"),
            schema="library",
        )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_charge_actions_org_created ON library.charge_actions (organization_id, created_at)"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_charge_actions_charge ON library.charge_actions (charge_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_charge_actions_batch ON library.charge_actions (batch_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS library.charge_actions")
    op.execute("DROP TABLE IF EXISTS library.charges")
    for column in ("fines_limit", "currency"):
        op.execute(f"ALTER TABLE library.library_settings DROP COLUMN IF EXISTS {column}")
    if _exists("loan_policies", "fine_policy_id"):
        op.drop_column("loan_policies", "fine_policy_id", schema="library")
    op.execute("DROP TABLE IF EXISTS library.fine_policies")
