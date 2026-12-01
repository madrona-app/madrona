"""Library: requests from the public catalog

Registered patrons may sign in to the public library catalog with a link
emailed to the address on their patron record, and request copies to use in
the reading room. Off until the library turns it on.

- library_settings: catalog_requests_enabled (not null, false) and
  catalog_requests_note, what patrons are told when they request.
- patrons: session_version (not null, 0), raised to end a patron's sessions,
  and last_signed_in_at.
- patron_login_tokens: one-time sign-in links, kept as keyed hashes.
- requests: placed_online (not null, false), for those the patron placed.

Row-level security for the new table comes from seeds/seed_rls_policies.py,
run at every start.

Revision ID: b6e1d3f27a48
Revises: 8c4f2a91d6e7
Create Date: 2026-12-02 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b6e1d3f27a48"
down_revision: Union[str, None] = "8c4f2a91d6e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so this may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE library.library_settings "
        "ADD COLUMN IF NOT EXISTS catalog_requests_enabled boolean NOT NULL DEFAULT false, "
        "ADD COLUMN IF NOT EXISTS catalog_requests_note text"
    )
    op.execute(
        "ALTER TABLE library.patrons "
        "ADD COLUMN IF NOT EXISTS session_version integer NOT NULL DEFAULT 0, "
        "ADD COLUMN IF NOT EXISTS last_signed_in_at timestamp with time zone"
    )
    op.execute("ALTER TABLE library.requests ADD COLUMN IF NOT EXISTS placed_online boolean NOT NULL DEFAULT false")
    if not _exists("patron_login_tokens"):
        op.create_table(
            "patron_login_tokens",
            sa.Column("token_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            sa.Column(
                "organization_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column(
                "patron_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("library.patrons.patron_id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            schema="library",
        )
    op.execute("CREATE INDEX IF NOT EXISTS ix_patron_login_tokens_patron ON library.patron_login_tokens (patron_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS library.patron_login_tokens")
    op.execute("ALTER TABLE library.requests DROP COLUMN IF EXISTS placed_online")
    op.execute(
        "ALTER TABLE library.patrons DROP COLUMN IF EXISTS last_signed_in_at, DROP COLUMN IF EXISTS session_version"
    )
    op.execute(
        "ALTER TABLE library.library_settings "
        "DROP COLUMN IF EXISTS catalog_requests_note, DROP COLUMN IF EXISTS catalog_requests_enabled"
    )
