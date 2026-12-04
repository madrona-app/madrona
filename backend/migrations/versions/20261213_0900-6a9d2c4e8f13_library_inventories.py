"""Library: inventories (stocktaking), and when a copy was last seen

- bib_items.last_seen_at: when staff last had the copy in hand (lent,
  taken back, put aside for a hold, handed out or back in the reading room,
  scanned in an inventory). Unknown for every copy until then: nothing
  before this revision recorded it.
- library.inventories: an inventory of a shelving location and those inside
  it, optionally between two call numbers; open, then closed; how many
  copies it marked missing.
- library.inventory_scans: each barcode scanned in an inventory, the copy it
  named, what it found, whether the copy was shelved elsewhere (and where)
  or out of shelf order, and the copy's status then.

Revision ID: 6a9d2c4e8f13
Revises: 4f1c7e9b2d86
Create Date: 2026-12-13 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "6a9d2c4e8f13"
down_revision: Union[str, None] = "4f1c7e9b2d86"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OUTCOMES = ("shelf", "on_loan", "status", "found", "lost", "withdrawn", "unknown", "again")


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


def _user(name: str) -> sa.Column:
    return sa.Column(name, sa.UUID(as_uuid=True), sa.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    if not _exists("bib_items", "last_seen_at"):
        op.execute("ALTER TABLE library.bib_items ADD COLUMN last_seen_at timestamptz")

    if not _exists("inventories"):
        op.create_table(
            "inventories",
            sa.Column("inventory_id", sa.UUID(as_uuid=True), primary_key=True,
                      server_default=sa.text("gen_random_uuid()")),
            sa.Column("organization_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("location_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("library.shelving_locations.location_id", ondelete="RESTRICT"), nullable=False),
            sa.Column("call_number_from", sa.String(100), nullable=True),
            sa.Column("call_number_to", sa.String(100), nullable=True),
            sa.Column("notes", sa.Text, nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="open"),
            sa.Column("marked_missing", sa.Integer, nullable=False, server_default=sa.text("0")),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            _user("started_by"),
            sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
            _user("closed_by"),
            sa.CheckConstraint("status IN ('open', 'closed')", name="check_inventories_status"),
            sa.CheckConstraint("(status = 'closed') = (closed_at IS NOT NULL)", name="check_inventories_closed"),
            sa.CheckConstraint("marked_missing >= 0", name="check_inventories_marked_missing"),
            schema="library",
        )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_inventories_org_started ON library.inventories (organization_id, started_at)"
    )

    if not _exists("inventory_scans"):
        op.create_table(
            "inventory_scans",
            sa.Column("scan_id", sa.UUID(as_uuid=True), primary_key=True,
                      server_default=sa.text("gen_random_uuid()")),
            sa.Column("organization_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False),
            sa.Column("inventory_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("library.inventories.inventory_id", ondelete="CASCADE"), nullable=False),
            sa.Column("barcode", sa.String(100), nullable=False),
            sa.Column("item_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("library.bib_items.item_id", ondelete="SET NULL"), nullable=True),
            sa.Column("outcome", sa.String(20), nullable=False),
            sa.Column("item_status", sa.String(20), nullable=True),
            sa.Column("misplaced", sa.Boolean, nullable=False, server_default=sa.text("false")),
            sa.Column("belongs_at", sa.String(500), nullable=True),
            sa.Column("out_of_order", sa.Boolean, nullable=False, server_default=sa.text("false")),
            sa.Column("scanned_at", sa.DateTime(timezone=True), nullable=False),
            _user("scanned_by"),
            sa.CheckConstraint(
                "outcome IN (" + ", ".join(f"'{o}'" for o in OUTCOMES) + ")", name="check_inventory_scans_outcome",
            ),
            schema="library",
        )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_inventory_scans_inventory ON library.inventory_scans (inventory_id, scanned_at)"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_scans_item ON library.inventory_scans (item_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS library.inventory_scans")
    op.execute("DROP TABLE IF EXISTS library.inventories")
    op.execute("ALTER TABLE library.bib_items DROP COLUMN IF EXISTS last_seen_at")
