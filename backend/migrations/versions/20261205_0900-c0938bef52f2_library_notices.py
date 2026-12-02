"""Library: notices to patrons

Emails telling patrons a copy is ready to collect, a loan is due soon, or
overdue, and the log of each one sent.

- notices: one row per loan or hold a notice is about, sent once (for a
  loan, once per due day and stage); a patron's notices of one kind found
  at one time share a batch_id, one email.
- library_settings.notices_hold_ready, notices_due_soon_days,
  notices_overdue_days (up to three days after the due day), notices_footer:
  every notice off until the library turns it on.

Notices use the circulation permissions, which exist already. Row-level
security for the new table comes from seeds/seed_rls_policies.py, run at
every start.

Revision ID: c0938bef52f2
Revises: 202ff2bc80b3
Create Date: 2026-12-05 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c0938bef52f2"
down_revision: Union[str, None] = "202ff2bc80b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so this may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def _add_check(table: str, name: str, condition: str) -> None:
    exists = op.get_bind().execute(
        sa.text("SELECT 1 FROM pg_constraint WHERE conrelid = to_regclass(:t) AND conname = :n"),
        {"t": f"library.{table}", "n": name},
    ).scalar()
    if not exists:
        op.execute(f"ALTER TABLE library.{table} ADD CONSTRAINT {name} CHECK ({condition})")


def _fk(name: str, target: str) -> sa.Column:
    return sa.Column(name, sa.UUID(as_uuid=True), sa.ForeignKey(target, ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    settings = "library.library_settings"
    op.execute(f"ALTER TABLE {settings} ADD COLUMN IF NOT EXISTS notices_hold_ready boolean NOT NULL DEFAULT false")
    op.execute(f"ALTER TABLE {settings} ADD COLUMN IF NOT EXISTS notices_due_soon_days smallint")
    op.execute(
        f"ALTER TABLE {settings} ADD COLUMN IF NOT EXISTS notices_overdue_days smallint[] NOT NULL "
        "DEFAULT '{}'::smallint[]"
    )
    op.execute(f"ALTER TABLE {settings} ADD COLUMN IF NOT EXISTS notices_footer text")
    _add_check(
        "library_settings", "check_library_settings_notices_due_soon_days",
        "notices_due_soon_days IS NULL OR notices_due_soon_days BETWEEN 1 AND 14",
    )
    _add_check(
        "library_settings", "check_library_settings_notices_overdue_days",
        "cardinality(notices_overdue_days) <= 3 "
        "AND 1 <= ALL(notices_overdue_days) AND 365 >= ALL(notices_overdue_days)",
    )

    if not _exists("notices"):
        op.create_table(
            "notices",
            sa.Column(
                "notice_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()"),
            ),
            sa.Column(
                "organization_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False,
            ),
            _fk("patron_id", "library.patrons.patron_id"),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("stage", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
            _fk("loan_id", "library.loans.loan_id"),
            _fk("hold_id", "library.holds.hold_id"),
            sa.Column("about_on", sa.Date(), nullable=False),
            sa.Column("title", sa.Text(), nullable=True),
            sa.Column("item_label", sa.Text(), nullable=True),
            sa.Column("batch_id", sa.UUID(as_uuid=True), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("attempts", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
            sa.Column("last_error", sa.String(500), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
            sa.CheckConstraint("kind IN ('hold_ready', 'due_soon', 'overdue')", name="check_notices_kind"),
            sa.CheckConstraint(
                "status IN ('queued', 'sent', 'failed', 'no_address')", name="check_notices_status",
            ),
            sa.CheckConstraint(
                "(kind = 'overdue' AND stage BETWEEN 1 AND 3) OR (kind <> 'overdue' AND stage = 0)",
                name="check_notices_stage",
            ),
            sa.CheckConstraint("(status = 'sent') = (sent_at IS NOT NULL)", name="check_notices_sent_at"),
            schema="library",
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_notices_hold ON library.notices (hold_id, kind) "
        "WHERE hold_id IS NOT NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_notices_loan ON library.notices (loan_id, kind, about_on, stage) "
        "WHERE loan_id IS NOT NULL"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_notices_org_created ON library.notices (organization_id, created_at)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_notices_patron ON library.notices (patron_id) WHERE patron_id IS NOT NULL"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_notices_batch ON library.notices (batch_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS library.notices")
    for column in ("notices_footer", "notices_overdue_days", "notices_due_soon_days", "notices_hold_ready"):
        op.execute(f"ALTER TABLE library.library_settings DROP COLUMN IF EXISTS {column}")
