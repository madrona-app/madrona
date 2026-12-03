"""Library: patron data going to other organizations, with consent and a log

- library.data_recipients: the other organizations the library may give
  patron data to, and what for (services/library_sharing.py).
- library.patron_consents: each patron's consent to their data going to a
  recipient, given and withdrawn, kept as history.
- library.disclosures: what patron data left, when, to whom, about whom.
- self_check_accounts.recipient_id: the other organization that runs a
  SIP2 account; empty, as for every account before, for the library's own.

Revision ID: 8d4f2a6c1e37
Revises: 5e8b1d3f7c92
Create Date: 2026-12-17 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "8d4f2a6c1e37"
down_revision: Union[str, None] = "5e8b1d3f7c92"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_METHODS = "('desk', 'form', 'email', 'telephone')"


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so these may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def _has_column(table: str, column: str) -> bool:
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = 'library' AND table_name = :t AND column_name = :c"
    ), {"t": table, "c": column}).scalar())


def upgrade() -> None:
    if not _exists("data_recipients"):
        op.execute(
            """
            CREATE TABLE library.data_recipients (
                recipient_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
                organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE,
                name varchar(200) NOT NULL,
                purpose text NOT NULL,
                contact varchar(500),
                is_active boolean DEFAULT true NOT NULL,
                created_at timestamptz DEFAULT now() NOT NULL,
                created_by uuid REFERENCES users (user_id) ON DELETE SET NULL,
                updated_at timestamptz DEFAULT now() NOT NULL,
                updated_by uuid REFERENCES users (user_id) ON DELETE SET NULL,
                CONSTRAINT check_data_recipients_name CHECK (btrim(name) <> ''),
                CONSTRAINT check_data_recipients_purpose CHECK (btrim(purpose) <> '')
            )
            """
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_data_recipients_org_name "
        "ON library.data_recipients (organization_id, lower(name))"
    )

    if not _exists("patron_consents"):
        op.execute(
            f"""
            CREATE TABLE library.patron_consents (
                consent_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
                organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE,
                patron_id uuid NOT NULL REFERENCES library.patrons (patron_id) ON DELETE CASCADE,
                recipient_id uuid NOT NULL REFERENCES library.data_recipients (recipient_id),
                given_at timestamptz DEFAULT now() NOT NULL,
                given_by uuid REFERENCES users (user_id) ON DELETE SET NULL,
                given_how varchar(20) NOT NULL,
                note varchar(1000),
                withdrawn_at timestamptz,
                withdrawn_by uuid REFERENCES users (user_id) ON DELETE SET NULL,
                withdrawn_how varchar(20),
                CONSTRAINT check_patron_consents_given_how CHECK (given_how IN {_METHODS}),
                CONSTRAINT check_patron_consents_withdrawn CHECK (
                    (withdrawn_at IS NULL) = (withdrawn_how IS NULL)
                    AND (withdrawn_how IS NULL OR withdrawn_how IN {_METHODS})
                ),
                CONSTRAINT check_patron_consents_order CHECK (withdrawn_at IS NULL OR withdrawn_at >= given_at)
            )
            """
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_patron_consents_current "
        "ON library.patron_consents (patron_id, recipient_id) WHERE withdrawn_at IS NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_patron_consents_recipient "
        "ON library.patron_consents (organization_id, recipient_id) WHERE withdrawn_at IS NULL"
    )

    if not _exists("disclosures"):
        op.execute(
            """
            CREATE TABLE library.disclosures (
                disclosure_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
                organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE,
                at timestamptz DEFAULT now() NOT NULL,
                channel varchar(20) NOT NULL,
                recipient_id uuid REFERENCES library.data_recipients (recipient_id),
                self_check_account_id uuid
                    REFERENCES library.self_check_accounts (self_check_account_id) ON DELETE SET NULL,
                user_id uuid REFERENCES users (user_id) ON DELETE SET NULL,
                patron_id uuid REFERENCES library.patrons (patron_id) ON DELETE SET NULL,
                patrons integer DEFAULT 1 NOT NULL,
                what varchar(500) NOT NULL,
                CONSTRAINT check_disclosures_channel CHECK (channel IN ('sip2', 'export')),
                CONSTRAINT check_disclosures_patrons CHECK (patrons >= 0),
                CONSTRAINT check_disclosures_sip2_recipient CHECK (channel <> 'sip2' OR recipient_id IS NOT NULL)
            )
            """
        )
    op.execute("CREATE INDEX IF NOT EXISTS ix_disclosures_org_at ON library.disclosures (organization_id, at DESC)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_disclosures_patron "
        "ON library.disclosures (patron_id, at DESC) WHERE patron_id IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_disclosures_recipient "
        "ON library.disclosures (recipient_id, at DESC) WHERE recipient_id IS NOT NULL"
    )

    if not _has_column("self_check_accounts", "recipient_id"):
        op.execute(
            "ALTER TABLE library.self_check_accounts "
            "ADD COLUMN recipient_id uuid REFERENCES library.data_recipients (recipient_id)"
        )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_self_check_accounts_recipient "
        "ON library.self_check_accounts (recipient_id) WHERE recipient_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS library.ix_self_check_accounts_recipient")
    op.execute("ALTER TABLE library.self_check_accounts DROP COLUMN IF EXISTS recipient_id")
    op.execute("DROP TABLE IF EXISTS library.disclosures")
    op.execute("DROP TABLE IF EXISTS library.patron_consents")
    op.execute("DROP TABLE IF EXISTS library.data_recipients")
