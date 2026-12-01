"""Library: holds

Patrons waiting to borrow a title, and copies put aside for them.

- holds: a patron's place in the queue for a title (or one copy), from
  waiting to ready on the hold shelf, then fulfilled by a loan, cancelled
  or expired.
- loan_policies.holds_allowed: patrons may place holds on copies lent under
  it. True for existing policies, as most libraries allow holds on what
  they lend.
- patron_categories.max_holds: how many holds its patrons may have open at
  once. Empty, no limit.
- library_settings.hold_pickup_days: how many open days a copy put aside
  waits on the hold shelf. 7.

Holds use the circulation permissions, which exist already. Row-level
security for the new table comes from seeds/seed_rls_policies.py, run at
every start.

Revision ID: a3e7c95d1f48
Revises: f4c81b2d6a95
Create Date: 2026-12-03 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a3e7c95d1f48"
down_revision: Union[str, None] = "f4c81b2d6a95"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OPEN = "status IN ('waiting', 'ready')"


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so this may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def _has_constraint(table: str, name: str) -> bool:
    return op.get_bind().execute(
        sa.text("SELECT 1 FROM pg_constraint WHERE conrelid = to_regclass(:t) AND conname = :n"),
        {"t": f"library.{table}", "n": name},
    ).scalar() is not None


def _add_check(table: str, name: str, condition: str) -> None:
    if not _has_constraint(table, name):
        op.execute(f"ALTER TABLE library.{table} ADD CONSTRAINT {name} CHECK ({condition})")


def _user_fk(name: str) -> sa.Column:
    return sa.Column(name, sa.UUID(as_uuid=True), sa.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)


def _fk(name: str, target: str) -> sa.Column:
    return sa.Column(name, sa.UUID(as_uuid=True), sa.ForeignKey(target, ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    op.execute(
        "ALTER TABLE library.loan_policies ADD COLUMN IF NOT EXISTS holds_allowed boolean NOT NULL DEFAULT true"
    )
    op.execute("ALTER TABLE library.patron_categories ADD COLUMN IF NOT EXISTS max_holds integer")
    _add_check(
        "patron_categories", "check_patron_categories_max_holds", "max_holds IS NULL OR max_holds BETWEEN 1 AND 1000",
    )
    op.execute(
        "ALTER TABLE library.library_settings ADD COLUMN IF NOT EXISTS hold_pickup_days integer NOT NULL DEFAULT 7"
    )
    _add_check("library_settings", "check_library_settings_hold_pickup_days", "hold_pickup_days BETWEEN 1 AND 60")

    if not _exists("holds"):
        op.create_table(
            "holds",
            sa.Column("hold_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            sa.Column(
                "organization_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False,
            ),
            _fk("patron_id", "library.patrons.patron_id"),
            _fk("bib_record_id", "library.bib_records.bib_record_id"),
            _fk("item_id", "library.bib_items.item_id"),
            sa.Column("item_level", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("suspended_until", sa.Date(), nullable=True),
            sa.Column("expires_on", sa.Date(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("cancel_reason", sa.String(500), nullable=True),
            sa.Column("placed_online", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("placed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            _user_fk("placed_by"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            _user_fk("updated_by"),
            sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
            _user_fk("ready_by"),
            sa.Column("pickup_by", sa.Date(), nullable=True),
            _fk("loan_id", "library.loans.loan_id"),
            sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
            _user_fk("closed_by"),
            sa.CheckConstraint(
                "status IN ('waiting', 'ready', 'fulfilled', 'cancelled', 'expired')", name="check_holds_status",
            ),
            sa.CheckConstraint(
                "(status IN ('fulfilled', 'cancelled', 'expired')) = (closed_at IS NOT NULL)",
                name="check_holds_closed_at",
            ),
            sa.CheckConstraint("cancel_reason IS NULL OR status = 'cancelled'", name="check_holds_cancel_reason"),
            sa.CheckConstraint(
                f"NOT ({_OPEN}) OR "
                "(bib_record_id IS NOT NULL AND patron_id IS NOT NULL AND (item_id IS NOT NULL OR NOT item_level))",
                name="check_holds_open",
            ),
            sa.CheckConstraint(
                "status <> 'ready' OR (item_id IS NOT NULL AND ready_at IS NOT NULL AND pickup_by IS NOT NULL)",
                name="check_holds_ready",
            ),
            schema="library",
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_holds_ready_item ON library.holds (item_id) WHERE status = 'ready'"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_holds_open_patron_record "
        f"ON library.holds (patron_id, bib_record_id) WHERE {_OPEN} AND NOT item_level"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_holds_open_patron_item "
        f"ON library.holds (patron_id, item_id) WHERE {_OPEN} AND item_level"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_holds_record_queue ON library.holds (bib_record_id, placed_at) "
        "WHERE status = 'waiting'"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_holds_org_status ON library.holds (organization_id, status)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_holds_patron ON library.holds (patron_id) WHERE patron_id IS NOT NULL")
    op.execute("CREATE INDEX IF NOT EXISTS ix_holds_item ON library.holds (item_id) WHERE item_id IS NOT NULL")


def downgrade() -> None:
    # Copies put aside for holds go back on the shelf.
    if _exists("holds"):
        op.execute(
            "UPDATE library.bib_items SET status = 'available' WHERE item_id IN "
            "(SELECT item_id FROM library.holds WHERE status = 'ready' AND item_id IS NOT NULL) "
            "AND status = 'awaiting_pickup'"
        )
    op.execute("DROP TABLE IF EXISTS library.holds")
    op.execute("ALTER TABLE library.library_settings DROP COLUMN IF EXISTS hold_pickup_days")
    op.execute("ALTER TABLE library.patron_categories DROP COLUMN IF EXISTS max_holds")
    op.execute("ALTER TABLE library.loan_policies DROP COLUMN IF EXISTS holds_allowed")
