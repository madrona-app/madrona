"""Library: lost copies, and refunds when they come back

A loan may now be declared lost, and the patron charged for the copy:

- bib_items.replacement_cost: what replacing the copy would cost.
- fine_policies: the overdue fine is optional (a library may charge only
  for lost copies); charge_replacement_cost, lost_item_fee and
  lost_processing_fee say what a lost copy is charged; refund_lost_fee,
  refund_processing_fee and lost_refund_days what is refunded when it comes
  back.
- loans.lost_at (the loan ended then, so returned_at with it), found_at and
  found_by; one unfound lost loan per copy.
- charges: kinds "lost" and "lost_processing" (one of each per loan), and
  refund_due, money paid that is owed back.
- charge_actions: kinds "found" (what was owed no longer is) and "refund"
  (money given back, by a method).

Revision ID: 3f8a1c6d2e94
Revises: 9c4d2a7e1b56
Create Date: 2026-12-08 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "3f8a1c6d2e94"
down_revision: Union[str, None] = "9c4d2a7e1b56"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_POLICY_COLUMNS = (
    ("charge_replacement_cost", "boolean NOT NULL DEFAULT true"),
    ("lost_item_fee", "numeric(10, 2)"),
    ("lost_processing_fee", "numeric(10, 2)"),
    ("refund_lost_fee", "boolean NOT NULL DEFAULT true"),
    ("refund_processing_fee", "boolean NOT NULL DEFAULT false"),
    ("lost_refund_days", "integer"),
)


def _add_check(table: str, name: str, condition: str) -> None:
    exists = op.get_bind().execute(
        sa.text("SELECT 1 FROM pg_constraint WHERE conrelid = to_regclass(:t) AND conname = :n"),
        {"t": f"library.{table}", "n": name},
    ).scalar()
    if not exists:
        op.execute(f"ALTER TABLE library.{table} ADD CONSTRAINT {name} CHECK ({condition})")


def _replace_check(table: str, name: str, condition: str) -> None:
    op.execute(f"ALTER TABLE library.{table} DROP CONSTRAINT IF EXISTS {name}")
    op.execute(f"ALTER TABLE library.{table} ADD CONSTRAINT {name} CHECK ({condition})")


def upgrade() -> None:
    op.execute("ALTER TABLE library.bib_items ADD COLUMN IF NOT EXISTS replacement_cost numeric(10, 2)")
    _add_check("bib_items", "check_bib_item_replacement_cost", "replacement_cost IS NULL OR replacement_cost > 0")

    op.execute("ALTER TABLE library.fine_policies ALTER COLUMN overdue_fine DROP NOT NULL")
    _replace_check("fine_policies", "check_fine_policies_overdue_fine", "overdue_fine IS NULL OR overdue_fine > 0")
    for column, kind in _POLICY_COLUMNS:
        op.execute(f"ALTER TABLE library.fine_policies ADD COLUMN IF NOT EXISTS {column} {kind}")
    _add_check("fine_policies", "check_fine_policies_lost_item_fee", "lost_item_fee IS NULL OR lost_item_fee > 0")
    _add_check(
        "fine_policies", "check_fine_policies_lost_processing_fee",
        "lost_processing_fee IS NULL OR lost_processing_fee > 0",
    )
    _add_check(
        "fine_policies", "check_fine_policies_lost_refund_days",
        "lost_refund_days IS NULL OR lost_refund_days BETWEEN 1 AND 3650",
    )

    op.execute("ALTER TABLE library.loans ADD COLUMN IF NOT EXISTS lost_at timestamp with time zone")
    op.execute("ALTER TABLE library.loans ADD COLUMN IF NOT EXISTS found_at timestamp with time zone")
    op.execute(
        "ALTER TABLE library.loans ADD COLUMN IF NOT EXISTS found_by uuid "
        "REFERENCES public.users (user_id) ON DELETE SET NULL"
    )
    _add_check("loans", "check_loans_lost", "lost_at IS NULL OR lost_at = returned_at")
    _add_check("loans", "check_loans_found", "found_at IS NULL OR (lost_at IS NOT NULL AND found_at >= lost_at)")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_loans_lost_item ON library.loans (item_id) "
        "WHERE lost_at IS NOT NULL AND found_at IS NULL AND item_id IS NOT NULL"
    )

    op.execute("ALTER TABLE library.charges ADD COLUMN IF NOT EXISTS refund_due numeric(10, 2) NOT NULL DEFAULT 0")
    _replace_check("charges", "check_charges_kind", "kind IN ('overdue', 'lost', 'lost_processing', 'manual')")
    _add_check("charges", "check_charges_refund_due", "refund_due >= 0 AND refund_due <= amount")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_charges_lost ON library.charges (loan_id, kind) "
        "WHERE kind IN ('lost', 'lost_processing') AND loan_id IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_charges_refund_due ON library.charges (patron_id) WHERE refund_due > 0"
    )

    _replace_check(
        "charge_actions", "check_charge_actions_kind",
        "kind IN ('payment', 'waiver', 'cancellation', 'found', 'refund')",
    )
    _replace_check(
        "charge_actions", "check_charge_actions_method",
        "(kind IN ('payment', 'refund') AND method IN ('cash', 'card', 'cheque', 'other')) "
        "OR (NOT kind IN ('payment', 'refund') AND method IS NULL AND reference IS NULL)",
    )
    _replace_check(
        "charge_actions", "check_charge_actions_note", "kind IN ('payment', 'refund', 'found') OR note IS NOT NULL",
    )


def downgrade() -> None:
    # The ledger before this revision has no lost charges, found or refund
    # actions, or refunds due, and fine policies always fine overdue loans:
    # what this revision added goes with it.
    op.execute("DELETE FROM library.charge_actions WHERE kind IN ('found', 'refund')")
    op.execute("DELETE FROM library.charges WHERE kind IN ('lost', 'lost_processing')")
    _replace_check(
        "charge_actions", "check_charge_actions_note", "kind = 'payment' OR note IS NOT NULL",
    )
    _replace_check(
        "charge_actions", "check_charge_actions_method",
        "(kind = 'payment' AND method IN ('cash', 'card', 'cheque', 'other')) "
        "OR (kind <> 'payment' AND method IS NULL AND reference IS NULL)",
    )
    _replace_check("charge_actions", "check_charge_actions_kind", "kind IN ('payment', 'waiver', 'cancellation')")

    op.execute("DROP INDEX IF EXISTS library.ix_charges_refund_due")
    op.execute("DROP INDEX IF EXISTS library.uq_charges_lost")
    op.execute("ALTER TABLE library.charges DROP CONSTRAINT IF EXISTS check_charges_refund_due")
    _replace_check("charges", "check_charges_kind", "kind IN ('overdue', 'manual')")
    op.execute("ALTER TABLE library.charges DROP COLUMN IF EXISTS refund_due")

    op.execute("DROP INDEX IF EXISTS library.uq_loans_lost_item")
    op.execute("ALTER TABLE library.loans DROP CONSTRAINT IF EXISTS check_loans_found")
    op.execute("ALTER TABLE library.loans DROP CONSTRAINT IF EXISTS check_loans_lost")
    for column in ("found_by", "found_at", "lost_at"):
        op.execute(f"ALTER TABLE library.loans DROP COLUMN IF EXISTS {column}")

    for name in ("lost_refund_days", "lost_processing_fee", "lost_item_fee"):
        op.execute(f"ALTER TABLE library.fine_policies DROP CONSTRAINT IF EXISTS check_fine_policies_{name}")
    for column, _ in reversed(_POLICY_COLUMNS):
        op.execute(f"ALTER TABLE library.fine_policies DROP COLUMN IF EXISTS {column}")
    # A policy that fined nothing for being late can't be kept as one that
    # does: those go, and loan policies naming them stop naming any.
    op.execute(
        "UPDATE library.loan_policies SET fine_policy_id = NULL WHERE fine_policy_id IN "
        "(SELECT fine_policy_id FROM library.fine_policies WHERE overdue_fine IS NULL)"
    )
    op.execute("DELETE FROM library.fine_policies WHERE overdue_fine IS NULL")
    _replace_check("fine_policies", "check_fine_policies_overdue_fine", "overdue_fine > 0")
    op.execute("ALTER TABLE library.fine_policies ALTER COLUMN overdue_fine SET NOT NULL")

    op.execute("ALTER TABLE library.bib_items DROP CONSTRAINT IF EXISTS check_bib_item_replacement_cost")
    op.execute("ALTER TABLE library.bib_items DROP COLUMN IF EXISTS replacement_cost")
