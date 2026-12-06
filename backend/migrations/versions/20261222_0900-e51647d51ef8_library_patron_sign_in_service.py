"""Library: patrons signing in to the catalog with an outside service

- library_settings.catalog_oidc_*: the library's OpenID Connect sign-in
  service (issuer, client id, encrypted client secret, label) and whether
  it is on (services/library_patron_oidc.py);
- library.patron_identities: a patron's account at it, linked by them.

Revision ID: e51647d51ef8
Revises: 62295930a729
Create Date: 2026-12-22 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e51647d51ef8"
down_revision: Union[str, None] = "62295930a729"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = (
    ("catalog_oidc_enabled", "boolean DEFAULT false NOT NULL"),
    ("catalog_oidc_label", "varchar(60)"),
    ("catalog_oidc_issuer", "varchar(500)"),
    ("catalog_oidc_client_id", "varchar(255)"),
    ("catalog_oidc_client_secret_encrypted", "bytea"),
)


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so it may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def _has_column(table: str, column: str) -> bool:
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = 'library' AND table_name = :t AND column_name = :c"
    ), {"t": table, "c": column}).scalar())


def _has_constraint(table: str, name: str) -> bool:
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM pg_constraint WHERE conrelid = to_regclass(:t) AND conname = :n"
    ), {"t": f"library.{table}", "n": name}).scalar())


def upgrade() -> None:
    for name, kind in _COLUMNS:
        if not _has_column("library_settings", name):
            op.execute(f"ALTER TABLE library.library_settings ADD COLUMN {name} {kind}")
    if not _has_constraint("library_settings", "check_library_settings_catalog_oidc"):
        op.execute(
            "ALTER TABLE library.library_settings ADD CONSTRAINT check_library_settings_catalog_oidc CHECK ("
            "NOT catalog_oidc_enabled OR (catalog_oidc_issuer IS NOT NULL AND catalog_oidc_client_id IS NOT NULL))"
        )
    if not _exists("patron_identities"):
        op.execute(
            """
            CREATE TABLE library.patron_identities (
                identity_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
                organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE,
                patron_id uuid NOT NULL REFERENCES library.patrons (patron_id) ON DELETE CASCADE,
                issuer varchar(500) NOT NULL,
                subject varchar(255) NOT NULL,
                linked_at timestamptz DEFAULT now() NOT NULL,
                last_used_at timestamptz
            )
            """
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_patron_identities_subject "
        "ON library.patron_identities (organization_id, issuer, subject)"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_patron_identities_patron ON library.patron_identities (patron_id, issuer)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS library.patron_identities")
    op.execute("ALTER TABLE library.library_settings DROP CONSTRAINT IF EXISTS check_library_settings_catalog_oidc")
    for name, _ in reversed(_COLUMNS):
        op.execute(f"ALTER TABLE library.library_settings DROP COLUMN IF EXISTS {name}")
