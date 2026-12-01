"""Library: material types and loan types, and a copy's of each

Each library keeps its own list of material types (what a copy is: a book,
a braille volume, an audio CD) and of loan types (how it lends: standard,
short loan, reading room only). A copy may have a material type, a loan
type, and a loan type for now. No existing copy has any of them.

Names are unique in a library whatever their case, and so are codes.

Revision ID: c7a2f4e19b30
Revises: b3d91f6a2c58
Create Date: 2026-11-30 23:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c7a2f4e19b30"
down_revision: Union[str, None] = "b3d91f6a2c58"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, primary key)
_TYPES = (("material_types", "material_type_id"), ("loan_types", "loan_type_id"))
# (item column, the type table it names)
_ITEM_COLUMNS = (
    ("material_type_id", "material_types"),
    ("loan_type_id", "loan_types"),
    ("temporary_loan_type_id", "loan_types"),
)


def _exists(table: str, column: str | None = None) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so these may already be there.
    if column is None:
        return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = 'library' AND table_name = :t AND column_name = :c"
    ), {"t": table, "c": column}).scalar())


def upgrade() -> None:
    for table, key in _TYPES:
        if not _exists(table):
            op.create_table(
                table,
                sa.Column(key, sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
                sa.Column(
                    "organization_id", sa.UUID(as_uuid=True),
                    sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False,
                ),
                sa.Column(
                    "created_by", sa.UUID(as_uuid=True), sa.ForeignKey("users.user_id", ondelete="SET NULL"),
                    nullable=True,
                ),
                sa.Column(
                    "updated_by", sa.UUID(as_uuid=True), sa.ForeignKey("users.user_id", ondelete="SET NULL"),
                    nullable=True,
                ),
                sa.Column("name", sa.String(100), nullable=False),
                sa.Column("code", sa.String(50), nullable=True),
                sa.Column("description", sa.Text(), nullable=True),
                sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
                sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
                sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
                sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
                schema="library",
            )
        op.execute(
            f"CREATE UNIQUE INDEX IF NOT EXISTS uq_{table}_org_name ON library.{table} (organization_id, lower(name))"
        )
        op.execute(
            f"CREATE UNIQUE INDEX IF NOT EXISTS uq_{table}_org_code ON library.{table} (organization_id, lower(code)) "
            "WHERE code IS NOT NULL"
        )

    for column, table in _ITEM_COLUMNS:
        if not _exists("bib_items", column):
            # No ON DELETE: a type in use cannot be deleted, and the check
            # waits for the end of the statement, so deleting an organization
            # takes its copies and types together.
            op.add_column(
                "bib_items",
                sa.Column(column, sa.UUID(as_uuid=True), sa.ForeignKey(f"library.{table}.{table[:-1]}_id"), nullable=True),
                schema="library",
            )
        op.execute(
            f"CREATE INDEX IF NOT EXISTS ix_bib_items_{column[:-3]} ON library.bib_items ({column}) "
            f"WHERE {column} IS NOT NULL"
        )


def downgrade() -> None:
    for column, _table in reversed(_ITEM_COLUMNS):
        op.execute(f"DROP INDEX IF EXISTS library.ix_bib_items_{column[:-3]}")
        if _exists("bib_items", column):
            op.drop_column("bib_items", column, schema="library")
    for table, _key in reversed(_TYPES):
        op.execute(f"DROP TABLE IF EXISTS library.{table}")
