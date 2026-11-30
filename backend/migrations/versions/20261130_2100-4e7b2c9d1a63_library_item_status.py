"""Library: item status and flags

A copy's status says where it is and what is happening to it; flags say
what holds of it whatever its status, each with a date and a reason.

- status: available, in_processing, missing, lost (set by staff) and
  checked_out, in_use, paged, awaiting_pickup, in_transit (set by
  circulation). "on_loan" becomes "checked_out". "withdrawn" stops being a
  status and becomes a flag: those copies get the flag, with no date (when
  they were withdrawn is not known), and the status "available".
- status_changed_at: since when the status holds. Existing copies get their
  last change, the nearest known bound.
- withdrawn, damaged, not_for_loan, restricted: each a flag with
  <flag>_on (date) and <flag>_reason, which only a set flag may have.

Revision ID: 4e7b2c9d1a63
Revises: 86597b1646ad
Create Date: 2026-11-30 21:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "4e7b2c9d1a63"
down_revision: Union[str, None] = "86597b1646ad"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Frozen: what this revision means, not what the models say later.
_FLAGS = ("withdrawn", "damaged", "not_for_loan", "restricted")
_STATUSES = (
    "available", "in_processing", "missing", "lost",
    "checked_out", "in_use", "paged", "awaiting_pickup", "in_transit",
)
_OLD_STATUSES = ("available", "on_loan", "missing", "withdrawn", "in_processing")
_TABLE = "library.bib_items"
_TRIGGER = "trg_bib_items_touch_record"


def _in_list(values: tuple[str, ...]) -> str:
    return f"status IN ({', '.join(repr(v) for v in values)})"


def _has_column(column: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so the columns may already be there.
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = 'library' AND table_name = 'bib_items' AND column_name = :c"
    ), {"c": column}).scalar())


def upgrade() -> None:
    if not _has_column("status_changed_at"):
        op.add_column(
            "bib_items",
            sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            schema="library",
        )
        op.execute(f"UPDATE {_TABLE} SET status_changed_at = updated_at")
    for flag in _FLAGS:
        if not _has_column(flag):
            op.add_column(
                "bib_items",
                sa.Column(flag, sa.Boolean(), nullable=False, server_default=sa.text("false")),
                schema="library",
            )
            op.add_column("bib_items", sa.Column(f"{flag}_on", sa.Date(), nullable=True), schema="library")
            op.add_column("bib_items", sa.Column(f"{flag}_reason", sa.String(500), nullable=True), schema="library")
        op.execute(f"ALTER TABLE {_TABLE} DROP CONSTRAINT IF EXISTS check_bib_item_{flag}_set")
        op.execute(
            f"ALTER TABLE {_TABLE} ADD CONSTRAINT check_bib_item_{flag}_set "
            f"CHECK ({flag} OR ({flag}_on IS NULL AND {flag}_reason IS NULL))"
        )

    op.execute(f"ALTER TABLE {_TABLE} DROP CONSTRAINT IF EXISTS check_bib_item_status")
    op.execute(f"UPDATE {_TABLE} SET status = 'checked_out' WHERE status = 'on_loan'")
    op.execute(f"UPDATE {_TABLE} SET withdrawn = true, status = 'available' WHERE status = 'withdrawn'")
    op.execute(f"ALTER TABLE {_TABLE} ADD CONSTRAINT check_bib_item_status CHECK ({_in_list(_STATUSES)})")


def downgrade() -> None:
    # The old statuses say less: every circulation status was "on loan", a
    # lost copy was "missing", and a withdrawn copy had no other status.
    # Damaged, not-for-loan and restricted had no place and are dropped.
    op.execute(f"ALTER TABLE {_TABLE} DROP CONSTRAINT IF EXISTS check_bib_item_status")
    if _has_column("withdrawn"):
        op.execute(f"UPDATE {_TABLE} SET status = 'withdrawn' WHERE withdrawn")
    op.execute(
        f"UPDATE {_TABLE} SET status = 'on_loan' "
        "WHERE status IN ('checked_out', 'in_use', 'paged', 'awaiting_pickup', 'in_transit')"
    )
    op.execute(f"UPDATE {_TABLE} SET status = 'missing' WHERE status = 'lost'")
    op.execute(f"ALTER TABLE {_TABLE} ADD CONSTRAINT check_bib_item_status CHECK ({_in_list(_OLD_STATUSES)})")
    # The datestamp trigger (seeds/seed_library_triggers.py) watches the
    # withdrawn column, so it goes first, and comes back as the previous
    # revision's seed made it.
    op.execute(f"DROP TRIGGER IF EXISTS {_TRIGGER} ON {_TABLE}")
    for flag in _FLAGS:
        op.execute(f"ALTER TABLE {_TABLE} DROP CONSTRAINT IF EXISTS check_bib_item_{flag}_set")
        for column in (f"{flag}_reason", f"{flag}_on", flag):
            if _has_column(column):
                op.drop_column("bib_items", column, schema="library")
    if _has_column("status_changed_at"):
        op.drop_column("bib_items", "status_changed_at", schema="library")
    if op.get_bind().execute(sa.text("SELECT to_regprocedure('library.touch_bib_records()')")).scalar():
        op.execute(
            f"CREATE TRIGGER {_TRIGGER} AFTER INSERT OR DELETE OR UPDATE OF holding_id, copy_number, enumeration, "
            f"chronology ON {_TABLE} FOR EACH ROW EXECUTE FUNCTION library.touch_bib_records()"
        )
