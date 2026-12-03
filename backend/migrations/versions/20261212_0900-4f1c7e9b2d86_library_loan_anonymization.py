"""Library: loans and holds that stop naming the patron

- library_settings.anonymize_after_days: how many days after a loan ends,
  or a hold closes, it stops naming the patron (0 by default: at the next
  run; empty: never). A library already here keeps its patrons' history,
  as it has until now, until it chooses otherwise: its settings are set to
  never, and a library with loans or holds but no settings is given a
  settings row saying so. So upgrading forgets nothing.
- loans.anonymized_at, patron_category_id (the patron's category when lent)
  and borrower_key (a code for the patron: services/library_privacy.py),
  both filled in for loans that name a patron; holds.anonymized_at.

Revision ID: 4f1c7e9b2d86
Revises: 8d3f6a1c2e57
Create Date: 2026-12-12 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
import hashlib
import hmac
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "4f1c7e9b2d86"
down_revision: Union[str, None] = "8d3f6a1c2e57"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists(table: str, column: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so these may already be there.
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


# As services/library_privacy makes the code, frozen here (a test checks they agree).
def _secret() -> bytes:
    from app.config import get_settings

    return hashlib.sha256(b"madrona-library-borrower-key\x00" + get_settings().secret_key.encode()).digest()


def _borrower_key(secret: bytes, org_id, patron_id) -> str:
    return hmac.new(secret, f"{org_id}:{patron_id}".encode(), hashlib.sha256).hexdigest()


def upgrade() -> None:
    bind = op.get_bind()

    if not _exists("library_settings", "anonymize_after_days"):
        op.execute("ALTER TABLE library.library_settings ADD COLUMN anonymize_after_days smallint DEFAULT 0")
        # Libraries already here keep their patrons' history until they choose.
        op.execute("UPDATE library.library_settings SET anonymize_after_days = NULL")
        op.execute(
            "INSERT INTO library.library_settings (organization_id, anonymize_after_days) "
            "SELECT DISTINCT organization_id, NULL::smallint FROM ("
            "  SELECT organization_id FROM library.loans UNION SELECT organization_id FROM library.holds"
            ") AS lending "
            "WHERE NOT EXISTS (SELECT 1 FROM library.library_settings s WHERE s.organization_id = lending.organization_id)"
        )
    _add_check(
        "library_settings", "check_library_settings_anonymize_after_days",
        "anonymize_after_days IS NULL OR anonymize_after_days BETWEEN 0 AND 3650",
    )

    if not _exists("loans", "patron_category_id"):
        op.add_column("loans", sa.Column(
            "patron_category_id", sa.UUID(as_uuid=True),
            sa.ForeignKey("library.patron_categories.patron_category_id", ondelete="SET NULL"), nullable=True,
        ), schema="library")
        op.execute(
            "UPDATE library.loans l SET patron_category_id = p.category_id "
            "FROM library.patrons p WHERE p.patron_id = l.patron_id AND p.category_id IS NOT NULL"
        )
    if not _exists("loans", "borrower_key"):
        op.add_column("loans", sa.Column("borrower_key", sa.String(64), nullable=True), schema="library")
        secret = _secret()
        pairs = bind.execute(sa.text(
            "SELECT DISTINCT organization_id, patron_id FROM library.loans WHERE patron_id IS NOT NULL"
        )).all()
        for org_id, patron_id in pairs:
            bind.execute(
                sa.text("UPDATE library.loans SET borrower_key = :k WHERE organization_id = :o AND patron_id = :p"),
                {"k": _borrower_key(secret, org_id, patron_id), "o": org_id, "p": patron_id},
            )
    if not _exists("loans", "anonymized_at"):
        op.add_column("loans", sa.Column("anonymized_at", sa.DateTime(timezone=True), nullable=True), schema="library")
    _add_check(
        "loans", "check_loans_anonymized", "anonymized_at IS NULL OR (patron_id IS NULL AND returned_at IS NOT NULL)",
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_loans_org_named_returned ON library.loans (organization_id, returned_at) "
        "WHERE patron_id IS NOT NULL AND returned_at IS NOT NULL"
    )

    if not _exists("holds", "anonymized_at"):
        op.add_column("holds", sa.Column("anonymized_at", sa.DateTime(timezone=True), nullable=True), schema="library")
    _add_check("holds", "check_holds_anonymized", "anonymized_at IS NULL OR (patron_id IS NULL AND closed_at IS NOT NULL)")


def downgrade() -> None:
    # Loans and holds that no longer name a patron stay that way: before this
    # revision they read as a deleted patron's.
    op.execute("ALTER TABLE library.holds DROP CONSTRAINT IF EXISTS check_holds_anonymized")
    op.execute("ALTER TABLE library.holds DROP COLUMN IF EXISTS anonymized_at")
    op.execute("DROP INDEX IF EXISTS library.ix_loans_org_named_returned")
    op.execute("ALTER TABLE library.loans DROP CONSTRAINT IF EXISTS check_loans_anonymized")
    for column in ("anonymized_at", "borrower_key", "patron_category_id"):
        op.execute(f"ALTER TABLE library.loans DROP COLUMN IF EXISTS {column}")
    op.execute(
        "ALTER TABLE library.library_settings DROP CONSTRAINT IF EXISTS check_library_settings_anonymize_after_days"
    )
    op.execute("ALTER TABLE library.library_settings DROP COLUMN IF EXISTS anonymize_after_days")
